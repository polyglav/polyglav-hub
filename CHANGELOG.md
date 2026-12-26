# Changelog

Newest first. Each version groups code and behavior changes.

## v0.14.0 - 2026-12-26

- Fixed catalog card action buttons
- Fixed project protocol task links
- Fixed project task progress refresh
- Fixed demo project navigation
- Added Projects demo coverage
- Fixed project agent permission checks
- Added project agent tools
- Fixed archive reference remapping
- Added project archive export import
- Fixed project trash restore cleanup
- Added project revisions and trash
- Fixed notification deduplication
- Added project notification events
- Fixed search result links
- Added project search indexing
- Fixed comment target links
- Added project comments and files
- Fixed calendar event timezone labels
- Added project calendar view
- Fixed custom field editor state
- Added project custom fields
- Added managed database schemas
- Added rollup database fields
- Added datetime range database fields
- Fixed task block link cleanup
- Added task checklist block links
- Added task block checkbox synchronization
- Fixed hub version for package compatibility
- Fixed project sharing dialog focus
- Added project access management screens
- Added project documents and notes
- Added protocol pages and task links
- Fixed task block suggestion focus
- Added task block suggestion controls
- Fixed task board column spacing
- Added project milestones and task views
- Added Projects app shell and project list
- Added project task and milestone APIs
- Added person and company directory
- Added task block lookup creation and checklist links
- Added project task progress calculations
- Added Projects app tables and project access grants
- Added block lifecycle events for app extensions
- Fixed block comment popover to show only comments and the composer

## v0.13.0 - 2026-12-22

- Fixed demo block comments, quote menu styling, and hover controls
- Changed demo identity, header badge, block interactions, and database open modes
- Updated product demo to current screens and overlays with all core apps installed
- Added Python 3.14 to CI
- Added CI lint, type, coverage, package, and smoke checks and fixed HTTP error handler typing
- Fixed chat secret storage without Polyglav

## v0.12.0 - 2026-12-21

- Added hub roles and permission checks
- Added hub role and user management API
- Added hub role and user management screens
- Added app install permission checks
- Changed Hub settings to Settings
- Added hide and manage actions to install app cards
- Added chat module package and event schema
- Added embedded Polyglav runtime adapter
- Added Polyglav permission broker and tool bridge
- Added chat session services and portability hooks
- Added app scoped agent profiles and secret storage
- Added app aware assistant turn API
- Added floating assistant scope controls
- Added Polyglav app package and chat screens
- Added Polyglav session sidebar and actions
- Added Polyglav settings and connection testing
- Added Polyglav archive and uninstall cleanup
- Fixed assistant scope button contrast and test kernel constraints
- Fixed package sync migration output
- Changed install app card actions to icons
- Changed temporary messages to top right toasts
- Fixed chat composer bottom layout
- Added Polyglav provider and model selection
- Fixed assistant button and app link
- Added hub settings tabs and role editor pages
- Added hub user editor and soft delete
- Removed legacy administrator settings
- Removed chat composer border and background
- Changed Polyglav provider settings to reveal models after connection
- Fixed OpenCode provider session headers
- Changed chat session titles to inline editing and removed duplicate rename actions
- Removed duplicate export button from chat header
- Moved new chat action beside app sidebar menu
- Fixed role and user table action alignment
- Fixed assistant script loading on app pages
- Fixed assistant placement to hide inside the Polyglav app
- Changed floating assistant into a bottom-right floating panel with outside click close
- Added shared icon scope controls and a no-context assistant scope
- Changed assistant actions and send button styling
- Fixed OpenCode session headers on Hub chat turns

## v0.11.0 - 2026-12-20

- Added interactive product demo
- Fixed app module checks and sidebar spacing
- Added app sidebar persistence and notification scopes
- Changed search submit and add view buttons
- Fixed block editor initialization and status spacing
- Fixed database title layout stability
- Changed revision version labels and version pages
- Changed calendar view date focus
- Fixed database field manager visibility and alignment
- Fixed slash input in block editor
- Changed search and comment icon controls
- Changed block editor canvas and block actions
- Added major revisions and history change previews
- Added board card movement
- Fixed database field manager layout and popup buttons
- Fixed hidden form visibility
- Fixed inline title edit layout
- Changed database error feedback
- Added database table field manager
- Changed view field visibility and order
- Changed database quick forms
- Fixed database table and view bar alignment
- Added shared inline title component
- Changed search field layout
- Removed primary backgrounds from add buttons
- Moved open full page action into record header
- Fixed database filter and sort menus
- Changed database side panel to overlay
- Changed database heading controls
- Added block creation to empty editor
- Changed comment actions and reply composer
- Changed app header badges
- Changed search popover controls

## v0.10.0 - 2026-12-19

- Removed app slug from app card tags
- Changed database configuration controls and button styles
- Removed duplicate pages and databases index screens
- Changed comment panel layout and styling
- Added shared icon picker component
- Added shared popover and menu component
- Changed timestamp display to localized relative time
- Fixed package asset access and dependency report closure
- Moved package tests into package folders
- Changed page and database creation flow
- Changed Pages and Databases sidebar and landing layout
- Fixed app slot isolation across package dependencies
- Moved app cards into shared component
- Added topbar search popover and inline search form
- Changed hub dashboard widgets and editor
- Fixed auth branding and removed theme toggle
- Added cleanup verification coverage
- Moved client status messages into locale catalog
- Added hub notifications and comments widgets
- Added database archive action to database menu
- Changed Databases app landing
- Changed Pages app landing
- Changed shell navigation
- Fixed undefined CSS design token references
- Fixed pytest test package discovery

## v0.9.0 - 2026-12-18

- Added databases app smoke coverage
- Added databases app integration and archive coverage
- Added databases app CSV export and database trash controls
- Added databases app record comments and history
- Added databases app filters and sorting
- Added databases app gallery and list views
- Added databases app board and calendar views
- Added databases app relation and page reference controls
- Added databases app designer fields and views
- Added databases app record dialog and full page modes
- Added databases app record editor and side panel
- Added databases app table view and record navigation
- Added databases app database list and creation flow
- Added databases app package navigation and landing

## v0.8.0 - 2026-12-17

- Added Databases module smoke coverage
- Added Databases module integration coverage
- Added database portability and uninstall hooks
- Added database CSV export
- Added database search indexing and tools
- Added database and record trash integration
- Added database record comments and revisions
- Added database record query API
- Added Databases module schema and view API
- Added database view and query service
- Added cross-app page reference resolution
- Added database record service
- Added database schema and attribute service
- Added Databases module database migrations
- Added bundled Databases module distribution

## v0.7.0 - 2026-12-16

- Added Pages app smoke coverage
- Added Pages app integration and archive coverage
- Added Pages app page kind management
- Added Pages app history backlinks and settings screens
- Added Pages app page and block comments UI
- Added Pages app page links files and images
- Added Pages app slash menu and block picker
- Added Pages app drag and drop block controls
- Added Pages app page editor and autosave
- Added Pages app page tree and creation flow
- Added Pages app package navigation and landing

## v0.6.0 - 2026-12-16

- Added Blocks and Pages module smoke coverage
- Updated comment panel for replies and editing
- Added page portability and uninstall hooks
- Added page search indexing and tools
- Added page trash integration
- Added page revisions and restore
- Added page and block comment targets
- Added page links and backlinks
- Added Blocks module editor UI primitives
- Added Pages module API and page kinds endpoints
- Added Pages module database migrations and services
- Added Blocks module API and validation
- Added Blocks module database migrations and services
- Added module template namespace loading
- Added bundled Blocks and Pages module distribution

## v0.5.0 - 2026-12-14

- Added core service smoke coverage
- Added core service integration coverage
- Added safe app uninstall
- Added archive import and ID remapping
- Added archive export service
- Added trash service and handlers
- Added revisions service and handlers
- Added search API and interface wiring
- Added search backend and indexer service
- Added notification event wiring
- Added notification inbox and header integration
- Added notification service and delivery interface
- Added comment API and panel component
- Added generic comment target and service
- Added file storage and API
- Added core service database migrations

## v0.4.0 - 2026-12-13

- Added shell and hub smoke coverage
- Added accessibility foundations and responsive polish
- Added hub settings and administrator screens
- Added profile and account screens
- Added app package diagnostics screen
- Added app access and invitation screens
- Added app general settings and declared settings screens
- Added app shell and slot composition
- Added apps catalog and installed app screens
- Added hub dashboard and widget editor screens
- Added dashboard widget registry and layout storage
- Added invitation preview and acceptance screens
- Added web sign-in and registration screens
- Added shell layout and navigation chrome
- Added icons and centralized English strings
- Added design tokens and theme support

## v0.3.0 - 2026-12-12

- Added package catalog smoke coverage
- Fixed package directory environment parsing
- Added dependency update integration coverage
- Fixed app package blueprint access guards
- Added app package diagnostics API
- Added fixture module and app packages
- Added app visibility and enablement lifecycle
- Added declared app settings API
- Added app catalog and installation flow
- Added package blueprint and static asset loading
- Added reusable UI slot and component registries
- Added extension runtime context and registries
- Added module and package lifecycle safeguards
- Added package catalog sync command
- Added namespaced package migrations
- Added dependency graph and update diagnostics
- Added extension catalog storage and migrations
- Added package, module, and app manifest schemas

## v0.2.0 - 2026-12-11

- Added identity flow smoke coverage
- Fixed readiness checks before migrations
- Added cross-app isolation tests
- Added instance administrator API
- Added membership and role management API
- Added installed app API
- Added app access requests
- Added invitations and invite-only joining
- Added permission matrix and app guards
- Added installed app model and memberships
- Added editable instance settings
- Added API tokens for automation
- Added profile and password endpoints
- Added registration and sign-in endpoints
- Added login and registration rate limits
- Added CSRF protection
- Added browser sessions
- Added audit logging service
- Added user accounts and password hashing

## v0.1.0 - 2026-12-10

- Added Docker and CI configuration
- Added test fixtures and smoke script
- Added CLI database and serve commands
- Added health and version endpoints
- Added request logging and security headers
- Added Flask application factory and API envelopes
- Added database boundary and migrations
- Added configuration loading
- Added Python package and CLI entry point
- Added repository foundation
