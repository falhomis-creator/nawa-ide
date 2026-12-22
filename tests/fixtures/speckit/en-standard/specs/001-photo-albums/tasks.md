# Tasks: Photo Albums

**Input**: Design documents from `/specs/001-photo-albums/`
**Prerequisites**: plan.md (required), spec.md (required for user stories)

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (e.g., US1, US2)

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Project initialization and basic structure

- [x] T001 Create project structure per implementation plan
- [x] T002 Initialize Vite project with dependencies in package.json
- [x] T003 [P] Configure linting and formatting tools

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core infrastructure that MUST be complete before ANY user story

- [x] T004 Setup SQLite schema in src/db/schema.sql
- [ ] T005 [P] Implement storage service in src/services/storage.js
- [ ] T006 [P] Setup routing in src/router.js

**Checkpoint**: Foundation ready - run `npm test` before user stories

**Verify**: `npm test -- storage` and `npm run lint`

---

## Phase 3: User Story 1 - Create albums (Priority: P1) 🎯 MVP

**Goal**: A user can create an album and see it on the main page

### Tests for User Story 1

- [ ] T007 [P] [US1] Contract test for album creation in tests/contract/test_albums.js

### Implementation for User Story 1

- [ ] T008 [P] [US1] Create Album model in src/models/album.js
- [ ] T009 [US1] Implement AlbumService in src/services/albums.js (depends on T008)

## Task 4: Drag and drop reordering

**Files**: `src/ui/dnd.js`, `tests/ui/test_dnd.js`

Verification: `npm test -- dnd`

- [ ] T010 [US2] Reorder albums by dragging
* [ ] T011 a star bullet is not an item

## Phase 3.1: Polish

- [ ] T012 [P] Documentation updates in docs/

## Dependencies & Execution Order

- Setup (Phase 1): No dependencies
- Foundational (Phase 2): Depends on Setup

## Notes

- [P] tasks = different files, no dependencies
