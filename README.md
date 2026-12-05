# CivicConnect — Phase 1
### Crowdsourced Civic Issue Reporting and Resolution System
*"Report. Track. Resolve."*

Phase 1 has the **same layout, UI/UX and features as Phase 2**. The only difference is storage:
Phase 1 has **no database**. Users, issues, supports and status history live in plain Python
lists/dicts in memory (top of `app.py`), so **all data resets when the server restarts**.
Phase 2 replaces these with MySQL.

## Features
- Citizen registration, login/logout, profile, forgot/reset password
- Admin login, dashboard (status + category stats), all-issues list with search/filter/pagination, CSV export
- Report / edit / delete issues (edit and delete only while `PENDING`), with map-picked location and photo upload (Pillow verifies real JPG/PNG content)
- Status lifecycle: PENDING → IN REVIEW → IN PROGRESS → RESOLVED, with admin remarks and a history timeline
- Support (vote) on issues, one per citizen
- Public map, live notification bell, CSRF protection

## Demo accounts (recreated on every start)
| Role | Email | Password |
|---|---|---|
| Admin | admin@civicconnect.com | Admin@123 |
| Citizen | citizen@example.com | Admin@123 |

Six demo issues around Morbi/Rajkot are preloaded.

## Run
```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000/ — no `.env` or database setup needed.

## How the in-memory "database" works
| Real DB concept | Phase 1 equivalent |
|---|---|
| `users`, `issues` tables | `users`, `issues` lists of dicts |
| `supports` table (unique per user+issue) | `supports` list of `(issue_id, user_id)` tuples |
| `issue_status_history` table | `status_history` list of dicts |
| `AUTO_INCREMENT` | `next_ids` counters + `take_id()` |
| `JOIN` / `COUNT(*)` | `with_details()` helper |
| `ON DELETE CASCADE` | `remove_issue()` |

## Viva note
**Why no database in Phase 1?** To prove the full Flask workflow (auth, roles, validation, CRUD,
admin tracking) in pure Python first; Phase 2 swaps the lists for MySQL without changing the UI.
