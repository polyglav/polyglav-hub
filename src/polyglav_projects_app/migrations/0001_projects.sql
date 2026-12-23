CREATE TABLE project_projects (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    planned_on TEXT,
    started_on TEXT,
    ended_on TEXT,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX project_projects_app_idx
    ON project_projects (app_id, status, updated_at);

CREATE TABLE project_teams (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    name TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX project_teams_app_idx ON project_teams (app_id, name);

CREATE TABLE project_team_members (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    team_id TEXT NOT NULL REFERENCES project_teams(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id),
    UNIQUE (app_id, team_id, user_id)
);
CREATE INDEX project_team_members_user_idx
    ON project_team_members (app_id, user_id, team_id);

CREATE TABLE project_access_grants (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    project_id TEXT NOT NULL REFERENCES project_projects(id),
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    role TEXT NOT NULL,
    granted_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id),
    UNIQUE (app_id, project_id, subject_type, subject_id)
);
CREATE INDEX project_access_grants_subject_idx
    ON project_access_grants (app_id, subject_type, subject_id, deleted_at);

CREATE TABLE project_milestones (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    project_id TEXT NOT NULL REFERENCES project_projects(id),
    title TEXT NOT NULL,
    due_on TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    kind TEXT NOT NULL DEFAULT 'undefined',
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX project_milestones_project_idx
    ON project_milestones (app_id, project_id, due_on);

CREATE TABLE project_tasks (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    project_id TEXT NOT NULL REFERENCES project_projects(id),
    milestone_id TEXT REFERENCES project_milestones(id),
    parent_id TEXT REFERENCES project_tasks(id),
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    priority TEXT NOT NULL DEFAULT 'normal',
    created_on TEXT NOT NULL,
    due_on TEXT,
    closed_on TEXT,
    assignee_person_id TEXT,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX project_tasks_project_idx
    ON project_tasks (app_id, project_id, status, due_on);
CREATE INDEX project_tasks_parent_idx
    ON project_tasks (app_id, parent_id, status);
CREATE INDEX project_tasks_assignee_idx
    ON project_tasks (app_id, assignee_person_id, status);

CREATE TABLE project_protocols (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    page_id TEXT,
    title TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL,
    timezone TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'created',
    previous_protocol_id TEXT REFERENCES project_protocols(id),
    next_protocol_id TEXT REFERENCES project_protocols(id),
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX project_protocols_time_idx
    ON project_protocols (app_id, starts_at, ends_at);

CREATE TABLE project_protocol_projects (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    protocol_id TEXT NOT NULL REFERENCES project_protocols(id),
    project_id TEXT NOT NULL REFERENCES project_projects(id),
    created_at TEXT NOT NULL,
    UNIQUE (app_id, protocol_id, project_id)
);
CREATE INDEX project_protocol_projects_project_idx
    ON project_protocol_projects (app_id, project_id, protocol_id);

CREATE TABLE project_companies (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    name TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'company',
    location_id TEXT,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX project_companies_app_idx ON project_companies (app_id, name);

CREATE TABLE project_locations (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'location',
    url TEXT NOT NULL DEFAULT '',
    parent_id TEXT REFERENCES project_locations(id),
    company_id TEXT REFERENCES project_companies(id),
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX project_locations_company_idx
    ON project_locations (app_id, company_id);

CREATE TABLE project_people (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    name TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'external',
    company_id TEXT REFERENCES project_companies(id),
    user_id TEXT REFERENCES users(id),
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX project_people_app_idx ON project_people (app_id, name);
CREATE INDEX project_people_user_idx ON project_people (app_id, user_id);

CREATE TABLE project_task_people (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    task_id TEXT NOT NULL REFERENCES project_tasks(id),
    person_id TEXT NOT NULL REFERENCES project_people(id),
    created_at TEXT NOT NULL,
    UNIQUE (app_id, task_id, person_id)
);
CREATE INDEX project_task_people_person_idx
    ON project_task_people (app_id, person_id, task_id);

CREATE TABLE project_task_protocols (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    task_id TEXT NOT NULL REFERENCES project_tasks(id),
    protocol_id TEXT NOT NULL REFERENCES project_protocols(id),
    created_at TEXT NOT NULL,
    UNIQUE (app_id, task_id, protocol_id)
);
CREATE INDEX project_task_protocols_protocol_idx
    ON project_task_protocols (app_id, protocol_id, task_id);

CREATE TABLE project_task_links (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    task_id TEXT NOT NULL REFERENCES project_tasks(id),
    linked_task_id TEXT NOT NULL REFERENCES project_tasks(id),
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    UNIQUE (app_id, task_id, linked_task_id)
);
CREATE INDEX project_task_links_linked_idx
    ON project_task_links (app_id, linked_task_id);

CREATE TABLE project_task_blocks (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    task_id TEXT NOT NULL REFERENCES project_tasks(id),
    block_id TEXT NOT NULL,
    link_kind TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    UNIQUE (app_id, block_id)
);
CREATE INDEX project_task_blocks_task_idx
    ON project_task_blocks (app_id, task_id, link_kind);

CREATE TABLE project_protocol_locations (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    protocol_id TEXT NOT NULL REFERENCES project_protocols(id),
    location_id TEXT NOT NULL REFERENCES project_locations(id),
    created_at TEXT NOT NULL,
    UNIQUE (app_id, protocol_id, location_id)
);

CREATE TABLE project_protocol_attendees (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    protocol_id TEXT NOT NULL REFERENCES project_protocols(id),
    person_id TEXT NOT NULL REFERENCES project_people(id),
    created_at TEXT NOT NULL,
    UNIQUE (app_id, protocol_id, person_id)
);
