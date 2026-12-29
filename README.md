# ClinMax PMO

Project management system for the full project life: Intake, Technical Review, Plan Check, Financial Proposal,
Award, Baseline, Execution (hours and milestones), Closeout and Closed. The look follows the approved design
`design/PMO_Design_V4.html`.

## First-time setup (Windows)

```
cd "D:\2027\01-Data Science\01-PMO"
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env            (then edit .env: host names, e-mail, database)
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py setup_pmo
```

`setup_pmo` creates the roles, departments and notification rules, and the first administrator `admin`.
It prints a temporary password once; it must be changed at the first sign-in.

## Running

Double-click `start_pmo.bat`, or run `.venv\Scripts\python manage.py serve --host 0.0.0.0 --port 8790`.
The same process sends the e-mails every minute. Open http://localhost:8790 .

## Trying it with sample data

On an **empty** database only: `.venv\Scripts\python manage.py demo_data`. It creates sample people and nine
projects in every stage, all built through the real workflow, and prints one shared password.
Use a separate data folder for this (set `PMO_DATA_DIR` in `.env`), never the real database.

## E-mail

Set `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` and `DEFAULT_FROM_EMAIL` in `.env`.
Every e-mail is sent right after the change that caused it is saved, in the background. If sending fails, it stays in
the outbox and is retried automatically. Until e-mail is configured, messages are kept as "Held" on the Notifications
page and can be sent later with "Send again".
Milestone-completed and closeout e-mails cannot be switched off.

When a user is created, or an admin resets a password, the temporary password is e-mailed to the user at once
(the e-mail address is required for new users). The password is never stored: the copy on the Notifications page
shows dots. Every completed route step sends one e-mail to the roles ticked on that step's row under Settings > Who is told
(one row per step, each with its own On box and roles); the details of the step are in that one e-mail.

## Data and backups

Everything lives in the `data` folder (or `PMO_DATA_DIR`): the database `db.sqlite3` and the uploaded originals in
`data\uploads`. Back up the whole folder. For many users, use PostgreSQL (`PMO_DB_*` in `.env`).

## Rules the system enforces on the server

- Stages move only through the workflow; each move checks the role, the stage and the open points.
- People see only the projects they are assigned to (Business Development owner, Technical Manager, or team member);
  Admin, PMO and Deputy GM see every project. Technical Managers also see new intakes waiting for a technical manager,
  so they can pick them up. Finance sees a project once it is added to the project's team. E-mails follow the same rule.
- Money (proposals, rates, costs) is visible only to Business Development, Finance, Admin and Deputy GM.
- Admin and Deputy GM always have every permission; their permissions cannot be reduced.
- Staff names are visible to managers and to the person themselves; others see a job title and an ID.
- An award needs only the client decision and its date; the approved amount is the latest proposal amount, and the
  signed Work Order or Purchase Order is attached as a file.
- The Deputy GM approves baselines and revisions; nobody approves a version they prepared.
- Approved baselines are never changed: a change is a new version with a reason.
- Hours: only on your own assigned milestones, never in the future, at most 24 hours a day across projects, a reason
  for changing saved hours, locked when the milestone is completed.
- A milestone can be completed only after working hours have been recorded on it.
- Closeout starts only when every milestone is completed; Closed needs both technical and financial closeout.
- Every change is written to the audit trail with the old and new value; audit entries cannot be changed.
- Actual cost = hours x the role rate valid on the day + other costs entered by Finance.

## Documents

Every uploaded file is an **attachment**: it is stored as it is, under a random name, with all its versions, and can be
downloaded; nothing is read from it. The values are typed in the forms of each step:

| Step | Attachment | Typed in the form |
|---|---|---|
| Intake | intake document | name, client, objective, scope, deliverables, dates, department |
| Technical Review | Operational Plan | milestones, dates, hours per role, feasibility and risks |
| Proposal | Financial Proposal (money roles only) | amount, currency, validity, lines per role |
| Award | signed Work Order or Purchase Order (money roles only) | decision and date |
| Baseline | Baseline & Kick-off Pack | milestones, people, hours |
| Closeout | technical documents; financial documents (money roles only, Closeout stage only) | closeout points and final status |

Accepted files: Word (.docx), Excel (.xlsx, .xls) and PDF, up to `PMO_MAX_UPLOAD_MB`. Each file is checked by its content,
so a renamed program is refused, and files with macros are refused.

## Tests

`sh run_tests.sh` (or `.venv\Scripts\python manage.py test tests --parallel 4`).
