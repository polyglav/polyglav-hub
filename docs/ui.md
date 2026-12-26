# User Interface

Status: design system, shell, and screen specification. v0.5.0 implements notifications, search, trash, archive export/import, and safe uninstall controls alongside the v0.4.0 shell. v0.6.0 adds reusable Blocks editor primitives and updated comment-panel controls. v0.7.0 implements the Pages app tree, editor, slash picker, links, files/images, comments, history, backlinks, settings, and page kind screens. v0.8.0 adds reusable Databases query/export contracts and v0.9.0 adds the Databases product screens: index, table, board, calendar, gallery, list, record side/dialog/full modes, filters/sorts, designer, comments, history, CSV, and trash actions.  v0.11.0 refines search and comment controls, adds the shared inline title, editable block canvas, database field management, board movement, revision versioning and history previews, app-persistent sidebars, notification scopes, and the interactive product demo. v0.12.0 adds hub role and user management screens, app install hide/manage actions, the floating Polyglav assistant, and the Polyglav chat app.

## Visual Language

The interface is monochrome, calm, and content-first.

- Light and dark themes are driven by CSS custom properties on `:root` and `[data-theme="dark"]`.
- Surfaces use neutral backgrounds, thin borders, and subtle elevation. Avoid brand colors, gradients, and decorative illustrations.
- One high-contrast accent is derived from the foreground color for primary buttons and active emphasis.
- Semantic colors are reserved for destructive actions, errors, success states, and warnings.
- Typography uses a system font stack with a monospace stack for ids, code, and technical metadata.
- Icons are inline SVG paths from a shared icon set with consistent stroke width and sizes of 14, 16, 20, and 24.
- Spacing, radius, typography, shadow, sidebar width, topbar height, and z-index values use design tokens.
- Reduced motion preference disables transitions and animations.
- A small no-flash theme bootstrap reads the stored theme from local storage before first paint.

Token groups defined in `tokens.css`:

- Colors: background, surface, surface variants, text, muted, faint, border, border strong, accent, accent foreground, danger, success, warning, and paired backgrounds.
- Typography: system sans and monospace stacks plus extra small, small, base, large, extra large, and display sizes.
- Spacing: 4, 8, 12, 16, 20, 24, 32, and 40 pixel steps.
- Radii: small, medium, and large.
- Shadows: small and medium elevation.
- Layout: sidebar width 264, topbar height 56, dropdown, dialog, and toast z-index layers.

## Shell Layout

```text
+----------------------+---------------------------------------------------+
| sidebar              | topbar: breadcrumbs, theme, search, notifications |
| header               +---------------------------------------------------+
| app switcher         |                                                   |
| app navigation       | main page content                                 |
| app sidebar content  |                                                   |
|                      |                                         assistant |
| user menu            |                                              FAB  |
+----------------------+---------------------------------------------------+
```

### Sidebar

- Header: Polyglav logo mark and name, plus icon buttons for hub Home and Apps.
- When an app is active, a floating popover app switcher lists accessible apps with icon, name, short metadata, and role. Selecting an app opens its landing route. A separator links to all apps.
- The sidebar navigation and sidebar content show only app-specific items. Hub-level items such as Overview, Members, Settings, and Apps are not repeated in the sidebar.
- Apps supply discrete sidebar content through slots. Examples include a session list with search and new action, a page tree with expand and collapse, or a records list. The active app sidebar stays rendered on app-scoped full-page screens such as settings, access, packages, trash, search, and notifications; only the main content area changes. The app navigation element is only rendered when it has content so empty navigation does not shift the sidebar section rule line.
- Apps with sidebar content place a compact section header with title, neutral icon-only add action, and an overflow menu. The overflow menu contains app settings, access, and packages. Trash appears when the trash service is available.
- Footer: user summary with avatar, name, and email opens a popover with Profile, Settings when the user has hub settings or user management access, and after a separator Sign out.
- On narrow screens the sidebar collapses behind a toggle and a backdrop.

### Topbar

- Breadcrumbs reflect the route hierarchy: Home, Apps, app name, then page or record context. Breadcrumbs stay on one line with truncation.
- Actions in order: theme toggle, search, and notifications. Search opens a popover with a composer-style growing textarea and a bottom row of right-aligned shared icon-only scope controls for This app, All apps, and Web plus an icon-only magnifier submit. The magnifier is disabled while the query is empty; when enabled it uses a round dark background matching the comment send button. The popup border is the only field boundary; icon buttons use transparent backgrounds with color-only hover and selected states. Search scope controls act as pressed switches. This app appears only inside an app; hub pages offer All apps and Web. The selected scope is submitted with the query. Submitting opens the search results page. Notification actions open the notification popover.
- No inline shell actions for app administration live in the topbar.

### Hub-Level Pages

On hub-level routes such as Home, Apps, Notifications, Search outside an app, Profile, and Settings:

- App context is empty.
- The app switcher is hidden.
- App sidebar content is empty.
- Breadcrumbs and page links point to hub routes.

## Screens

### Auth

- Centered card with inline logo and brand name link, title, and form. No theme toggle on auth screens.
- Sign in fields: email and password with demo-free empty defaults and autocomplete hints.
- Register fields: display name, email, password, confirmation, and password hint text.
- Login and register forms switch through separate routes. Errors render in alert regions.
- Invite acceptance uses the same card with the inviting app name and prefilled email when available.

### Hub Home

- Header: title Home, short description, All apps button, and Edit widgets button.
- Content is a full-width 12-column responsive dashboard grid of user-selected widgets.
- Built-in widgets use real available data: Needs attention combines pending access requests and unread notifications with app tags, and Open comments lists open top-level threads with app tags. Widgets from other modules such as chat are registered when those modules are active.
- Widgets support enabled state and width spans of one third, half, or full width.
- Empty state when no widgets are enabled links to widget editing.

### Home Widget Editor

- Header with Cancel link.
- Compact table with enabled, widget, order, and width columns.
- Save action returns to Home with a toast. Reset action appears when a custom layout exists.

### Apps

- Header: title Apps, description, Import archive action, and primary Install app button linking to the catalog screen.
- Section "Your apps" with count and a responsive card grid shared with the install catalog. Each card shows a plain icon inline with the name, a corner version tag in `vX.Y.Z` form, description, role, member count, and opens the app landing route. Cards in a row stretch equally and actions stay at the bottom.
- Section "Not available to you" lists installed apps the user cannot access with the shared card, showing the slug and version tag, access state, and either Join for open apps or Request access for locked apps, with a pending indicator after request submission.
- A Disabled apps section lists disabled apps the user can manage with a real Re-enable action.
- Install app screen lists catalog app definitions with the same shared card element, version corner tag, description, installed state, and bottom-aligned Install or Open action. Installed cards use icon-only actions for Open, per-user Hide or Show, and Manage app settings, with accessible labels and titles. Card action buttons stay compact when icon-only; full-width buttons include a visible label. The Open action uses the `box-arrow-in-up` icon. Installation requires the hub app install permission and is hidden otherwise. Installing derives the app name and slug from the definition and creates at most one instance.
- There is no blank-app creation form and no user-selected module or slug configuration.
- Catalog screen lists installable definitions with package and diagnostic state.
- Import archive screen uploads an archive and explains exclusions, definition-version matching, and installed-definition conflicts.

### App Landing And Sidebar

- Each app definition supplies a landing route, sidebar content, and package styles through UI slots. Slot providers render only for packages in the active app dependency closure; hub chrome stays consistent.
- App landing headers show a version-only package tag in `vX.Y.Z` form consistent with app cards.
- The shell renders one app section header with the app title, package-provided primary create actions, and the shared app overflow menu. Package sidebar templates render content only and do not repeat headings or create controls.
- App navigation items use icon and label with an active state on the matching route; apps with their own content-first sidebar do not duplicate navigation links.
- App overflow menus and settings links are app-specific.
- Reusable editing surfaces such as block drag-and-drop come from module UI components and are composed by product apps.

### App Settings

Tabs: General, Access, Packages.

- General: declared description, join policy, and definition-declared typed settings. App name and slug are fixed by the definition. The danger zone offers Export archive, disable/re-enable, and owner-only uninstall requiring the exact slug and archive-export confirmation. No rename or immediate unlink occurs.
- Access: header with member count and Invite button. A secondary tab row switches People, Pending invitations, and Requests. People table lists name, email, role, and actions including role change, remove, and leave where permitted. Pending invitations list email, role, expiry, and revoke action. Invite creates a link-only invitation and displays the generated URL once for copying. Requests lists pending access requests with approve and deny actions. No email is sent by the kernel.
- Packages: read-only view of the app definition package, required modules with installed versions and constraints, reverse dependents, package health, and diagnostics. Modules are hub capabilities and are not configured or toggled per app. Package lifecycle and updates link to hub-level package administration.
- Shared module UI such as the Blocks drag-and-drop editor appears here through module components rather than app-owned duplicate controls.

### Notifications

Notifications include header unread count, recent popover, Local/Global scope and an unread-only toggle, app or hub badges, mark read, and mark all read.

- Header with unread count and Mark all read action.
- Scope tabs Local, shown only inside an app, and Global for all accessible app and hub notifications, plus an Unread toggle.
- List of notifications with title, body, app or hub badge, timestamp, link to target, and read state.
- Empty states for no notifications and no unread notifications without an All button.

### Search

Search is implemented in v0.5.0 with hub and app-scoped screens, app/global/configured web scopes, escaped highlighted snippets, app badges, and topbar search links.

- Search form with inline query input and Search button; scope tabs switch This app, All apps, and Web.
- Scope buttons: This app when inside an app, All apps, and Web when configured.
- Results list with target title, app badge, safe highlighted snippet, and link.
- Empty and no-result states. Web scope explains when web search is not configured.

### Trash

Trash is implemented in v0.5.0 with the app overflow link, entry list, restore, permanent purge confirmation, and administrator-only actions.

- App-scoped Trash reachable from the app section overflow menu.
- List of soft-deleted items with entity label, title, deletion time, restore action, and permanent purge action with confirmation.
- Purge is restricted to users with admin permissions.

### Profile

- Account details form with display name and email.
- Change password form with current, new, and confirmation fields and password hint.
- Flash messages and temporary action feedback render as dismissible top-right toasts below the topbar. Errors stay announced as alerts; persistent form validation stays inline.

### Settings

- Tabs: Info, System, Roles, and Users, visible per hub permission.
- Info shows hub version and the non-secret deployment configuration table.
- System contains the instance settings form with allow registration, invitation lifetime, minimum password length, session lifetime, maximum upload size, and base URL fields.
- Roles lists hub roles with icon-only edit and delete actions on custom roles only. Actions stay in one horizontal row in a compact non-wrapping column. Create and edit use dedicated role editor pages with name, description, permission checkboxes, and save or cancel actions. System roles are read-only and show no edit control.
- Users lists current and soft-deleted accounts with hub roles, account state, and icon-only edit, disable or enable, soft delete, and restore actions. Edit opens a dedicated user page with one role checkbox form and one Save action.

### Assistant Surfaces

These surfaces are provided by the Chat module.

- A floating assistant button appears on hub pages and non-Polyglav app pages and is hidden on auth routes and throughout the Polyglav app.
- The assistant opens as a floating card anchored above the bottom-right button with header showing Polyglav, current context label, a box-arrow-up-right link to the Polyglav app chat or apps window, and close button. The button stays visible while open and acts as a toggle. Clicking outside the floating card or pressing Escape closes it.
- The composer remains pinned to the bottom of the card. Scope controls use the shared search-popup icon control styling with transparent selected state, but behave as a radio group: This app inside an app, All apps everywhere, and Web only. Clicking the selected option clears it, leaving no context selected so the turn uses only the model knowledge pool. Switching scope clears transient turns and attachments.
- Empty state shows a context title, copy, and vertically stacked suggestion actions above the input.
- Turns show user prompt and safe assistant answer in a live region.
- Composer has an auto-growing textarea, attachment picker, attachment chips with remove actions, context radio controls on the left, and attachment, stop, and send actions on the right. Enter sends and Shift+Enter inserts a newline. The send button matches the comments composer round style: transparent when disabled or empty and accent-filled when ready. Status feedback appears above the action row.
- Context follows the current hub, app, page, record, or module route. Changing context resets transient turns and files.
- The Polyglav app provides full-page chat with a session sidebar, search, a plus-button new chat action beside the app sidebar menu, inline session title editing through the shared inline title component, export Markdown or JSON under the session actions menu, delete and restore, streaming output, thinking and tool activity, permission prompts, error retry, and copy actions. Its settings panel is composed into app settings and never shows stored secrets.

## Shared Components

- Shared inline title components render a title as heading text, activate a full-width input on click or keyboard by hiding the heading while editing, save on Enter or blur, cancel on Escape, and keep title typography consistent across Pages and Databases.

- Icon selectors use a reusable popup icon picker with a trigger, icon grid, selected state, hidden form field, outside-click close, and keyboard focus return.

- Buttons: default, primary, ghost, danger, small, disabled, and icon-only.
- Form controls: text, email, password, search, select, textarea, checkbox, radio, file, field label, hint, and error text.
- Cards, widgets, list items, tables, badges, avatars, tabs, toolbars, search tabs, and code spans.
- Menus and popovers use one shared component built on native details elements with right alignment where needed, outside-click close, one open popover at a time, and Escape focus return. Cascading database menus share the same submenu styling.
- Dialog for confirmations and permission prompts with focus trap behavior.
- Toast stack with live region announcements.
- Alerts for error, success, and warning messages.
- Empty states with short explanation and primary action.
- Comment panel uses one shared borderless layout: author avatar, relative timestamp, status, body, anchor label, indented replies, attachment chips, and one compact composer with actions revealed on focus or content. Reply, Resolve, Edit, and Delete are icon-only buttons with accessible labels on the author line; Reply selects a reply target, inserts or preserves an author mention in the single composer, and shows a removable reply indicator.
- Markdown content styles limited to safe headings, paragraphs, lists, blockquotes, code, and preformatted blocks.

## Accessibility

- Target practical WCAG AA contrast in both themes.
- Provide a skip link to main content, one main landmark, labeled navigation regions, and labeled forms.
- Use visible focus outlines with offset and never remove focus indication without replacement.
- Menus, popovers, dialogs, and assistant sheets support keyboard navigation, Escape close, and focus return.
- Announce dynamic errors, toasts, and streaming status through appropriate live regions.
- Use native buttons for actions and links for navigation. No click handlers on generic containers.
- Respect reduced motion, support keyboard resizing, and keep touch targets usable on small screens.
- Decorative icons are hidden from assistive technology. Icon-only buttons require accessible names.
- Escape all user content. Agent Markdown renders through a safe subset without raw HTML.

## Responsive Behavior

- Above 1040 pixels: two or three column dashboard cards and full sidebar.
- Below 1040 pixels: dashboard widgets collapse to usable spans and grids reduce columns.
- Below 900 pixels: sidebar becomes an off-canvas panel with backdrop and topbar toggle. Main content padding reduces.
- Below 700 pixels: assistant sheet uses available width, tables become horizontally scrollable containers, and comment controls stay reachable.
- Below 600 pixels: page headers stack actions below copy, cards use single column, and auth cards reduce padding.

## Dates And Times

- Server-rendered and client-updated timestamps use semantic `<time>` elements with an ISO value and readable title.
- Display defaults to localized relative time such as `just now`, `1 hour ago`, or `2 days ago`; locale catalogs define relative strings and the absolute date format.

## Centralized Strings

- Kernel Python and shared JavaScript read user-facing messages from the centralized locale catalog.
- Templates pass translated strings for labels and messages where server rendering is used.
- Bundled package scripts load the same catalog through the shared i18n module instead of embedding user-facing English status, error, or confirmation strings.
- English is the initial locale. Layouts tolerate longer translations without clipping controls.


## Blocks Editor Primitives

The Blocks package supplies a reusable document-style editor macro, stylesheet, and ES module. Blocks render as a styled content area with a gutter for insert-below and drag handles, aside comment and action menus, task checkboxes, headings by level, list markers, quote, callout, code, divider, page-link, file, and image rendering. An empty writable editor shows an editable canvas with a placeholder instead of a separate empty panel; typing creates the first block, typing slash opens the block picker without leaving the slash character beside the placeholder, and Enter starts a new block. The status live region collapses completely while empty so it does not create spacing above the first block. Slash filtering state is held by the picker while the block remains empty and the placeholder is hidden during slash selection. Backgrounds stay contained inside block boundaries on hover and focus. The insert plus opens the block picker at the insertion point. The block menu includes Turn into choices, move, duplicate, and delete, and Backspace at a block start merges or removes blocks. Inline text saves debounce through the block API; Enter creates the next block, markdown shortcuts convert block types, Alt+ArrowUp and Alt+ArrowDown move blocks, and drag-and-drop uses before/after indicators. The slash picker is anchored to the active block with filtering, keyboard selection, page-link picking, and file or image upload. Controls are app-scoped, avoid inline event handlers, announce status through a live region, and respect reduced motion. The editor emits bubbling lifecycle events for block creation, updates, task toggles, deletion, and reordering. Event details include the app and container scope so consuming apps can enhance blocks without adding app branches to Blocks.


The reusable comments panel includes auto-growing composers with attach buttons, optional mention popovers for people and pages, file chips with removal before upload, disabled send state, edit forms with expanded-state controls, delete and resolve/reopen actions, moderation visibility, attachment detach controls, and a polite live status region. Comment actions share the author line. Reply selects a parent comment for the single panel composer, adds or preserves the author mention, and exposes a removable reply indicator instead of rendering per-comment reply forms. All user content remains escaped and actions call the existing comment APIs.


The Pages app landing shows real pages as a card grid with icon, title, update time, and nesting state, with an empty state that creates an untitled page directly. The Pages app adds an icon-bearing nested sidebar tree using native expandable details and a page-centric workspace inside a bordered page card. There is no duplicate page index screen; page management lives in the editor and page settings. Tree markup uses package templates and preserves escaping and keyboard-operable controls.


The Pages app editor composes the shared Blocks editor with inline title and icon autosave, a paging menu for backlinks, history, settings, and page kinds, updated/version metadata, and a polite save-status live region. Title and icon edits update the page and coalesced snapshot through module APIs without reloading the document.


The Pages app composes the Blocks editor without duplicating block controls. Pointer drag starts from the gutter handle, keyboard moves preserve focus, task toggles persist, and live status messages report saves and errors. The block comment popover contains only the comment list and composer, without a title or surrounding padding. Escape and outside clicks close it.


The Pages app editor provides the anchored slash block picker listing every active block type including heading levels, page link, file, and image. It supports type filtering, ArrowUp/ArrowDown selection, Enter insertion, Escape close with focus return, a searchable page picker for page links, and polite live announcements.


The Pages app renders page-link blocks as links with missing-page states, file blocks with named download links, and image blocks with previews and downloads. Choosing file or image from the block slash picker uploads through the Files API and updates the block in place, with explicit missing-file states after deletion.


The Pages app editor embeds the reusable comments panel for page-level threads and shows block comments in a popover anchored to each block comment bubble with a count indicator. Both use the core API-backed reply, edit, resolve, delete, moderation, mention, chip, and attachment controls with live status and escaped content.


The Pages app provides compact Backlinks, History, and Page settings subviews with back-to-page controls. Backlinks list active source pages. History lists versions with semver-style labels, Major and Minor badges, change summaries against the previous version, and an icon-only box-arrow-up-right link to a full read-only version page with a back link to the list and confirmed restore action. The current minor version has a Mark major popover with an optional label input. Page settings edit title, icon, and parent with placement, kind, and metadata fields in an advanced section, and expose confirmed recursive subtree delete to app Trash.


The Pages app page kind management screen lists per-app kinds and edits field rows with key, label, type, and required state. It validates schemas through module services, exposes kinds in page settings, and does not seed pages or kinds beyond on-demand defaults.


## Databases App Screens

The Projects app landing lists only accessible private projects and provides a create-project form for writers. The app sidebar lists the same accessible projects and marks the current project. Project pages show project metadata, status, completion progress, task rows with due dates and priorities, and milestones. Writers can add tasks and milestones and toggle task completion from the project page. When task block lookup is enabled in app settings, a new task block opens suggestions from accessible project tasks and offers explicit create and ignore actions. Protocol pages combine a time range with shared Blocks content, previous and next navigation, and task blocks linked to the project. Project documents and standalone notes use the same Pages records and Blocks editor, with documents scoped to a project and notes listed from the Projects landing screen. Project owners and managers can review user grants, add a member with a project role, and revoke non-owner grants from the project page.

The Databases app landing shows real databases as a card grid with icon, title, description, and record, field, and view counts, with an empty state that creates an untitled database directly. The Databases app uses app-scoped package assets and a sidebar database list. There is no duplicate database index screen; the database heading uses the shared inline title component and icon picker, activating inline editing on click and keyboard activation. The database heading omits a redundant database-type badge. The database overflow menu includes Fields and views, Open as, Export CSV, and confirmed Archive database actions, with recovery through app Trash. Each database page provides view tabs with a visible compact plus button to add a view and real table, board, calendar, gallery, and list projections from persisted records. Table columns use vertical separators, and table headers include a dedicated trailing cell with a centered compact plus button to add a column. Quick add-view and add-column popovers anchor directly below their trigger. Compact create actions use neutral icon buttons and page-level create actions use primary buttons with a plus icon and label.

The record editor supports side panel, centered dialog, and full-page routes, with typed controls, relation record pickers, accessible page-reference pickers, unavailable-reference states that omit target identifiers, saves, deletions, comments, and history restoration. Record history lists semver-style Major and Minor versions with change summaries, Mark major controls for the current version, icon-only links to full read-only version pages, and restore actions. The side record panel is a fixed right-side overlay with a backdrop and never narrows the table or other view content. Side and centered record headers keep a box-arrow-up-right full-page action beside close for saved records. Filters and multiple sorts persist in view configuration through module APIs; their toolbar triggers show active-count badges, each popup has one heading, and CSV exports the active filtered and sorted view. Database interaction errors appear inline in forms or as shared toasts instead of browser alerts. Table views include a trailing field-manager button that opens a left-aligned popup aligned to the trigger, with a stable width, left-aligned field names, drag handles, eye visibility toggles, and a separate inline edit view opened from the pencil action. Nested menu icon buttons keep their compact widths instead of inheriting full-width menu-item styling. Popup buttons retain normal button styling inside menus, including Add view, Add field, and Save. All field header and data cells render in the table with hidden state applied to invisible columns, so toggling visibility updates immediately without reloading. Newly created fields are appended to the active view order and shown by default. Field visibility and order persist per view in view configuration while Title remains the fixed first column. Board cards can be dragged between columns or moved with a per-card group selector; edits persist through the record API with optimistic movement and error rollback. Calendar view defaults to the month of the latest dated record, uses the selected record date when one is open or requested, highlights the focused day, and scrolls that day into view. The Fields and views designer and quick add popups edit typed fields, select options, relation targets, page-reference multiplicity, and view configurations with inline error feedback and a live status region. Board view creation selects a compatible select group field, calendar view creation selects a date field, and quick add-column forms expose the field type and type-specific configuration.
