---
worth: yes
added: 2026-12-08
---
# UC-01 stops before Submit: a Submitted timecard cannot be cleaned yet

The team's UC-01 (`../project/timesheet-localization-use-cases.md`, steps 1-2-4-6-7) ends with a real Submit
and checks the confirmation and the Submitted status. For now UC-01 runs without Submit (decision 2026-12-08).

Why: a run has two passes in the same week. After the EN pass the week would hold a Submitted timecard, and the
cleanup before the FR pass only deletes Saved ones (`passes.py`).

## How Submit works in this org (read and tested 2026-12-08, brief 11)

- A standard Salesforce approval process: `PLATO_Timecard_Approval_Process` (`ProcessDefinition`
  `04aJQ00000079Y2YAI`, active; three older ones on `pse__Timecard_Header__c` are obsolete or inactive). No
  `ProcessInstance` of a timecard existed before the test; the org held only two Saved timecards (other users).
- Submit through the API works as staff: update the header to `pse__Status__c = Submitted` and
  `pse__Submitted__c = true`. Certinia then submits it to the approval process itself
  (`pse__Disable_Approval_Auto_Submit__c` is false): a Pending `ProcessInstance` with `SubmittedById` = staff,
  one `ProcessInstanceWorkitem` whose actor is the manager (Ellery Furlong).
- `pse__Approver__c` holds the project's PM (Jackson Lee) while the timecard is Saved and switches to the
  resource's manager (Ellery) on Submit.
- A timecard can be created through the API as staff: a header (resource, project, assignment, the week, day hours,
  `Saved`) plus one `pse__Task_Time__c` on a project task (`Analysis`), the same shape the UI saves.
- Both roles have create/edit/delete on `pse__Timecard_Header__c` (describe). Neither may read `ObjectPermissions`,
  validation rules or the approval process metadata (no View Setup, no Metadata API).

## Options, tested live on staff's own timecards in the current week

| | Option | Result |
|---|---|---|
| a | staff deletes the Submitted timecard | blocked: `ENTITY_IS_LOCKED` (the approval lock) |
| b | staff recalls, then deletes | REST `/process/approvals` with `actionType: Removed` (contextId = the workitem): `UNKNOWN_EXCEPTION` (Reject on the same resource works, see c). Anonymous Apex as staff (`sf apex run`, `Approval.ProcessWorkitemRequest` with action `Removed`): **works**. The timecard is `Saved`, `Submitted = false`, the instance `Removed`; staff then deletes it |
| c | the manager rejects, staff deletes | **works**: REST `/process/approvals`, `actionType: Reject`, as the manager (contextId = the workitem) → `Rejected`, `Submitted = false`, unlocked; staff deletes it |
| d | the manager deletes it | blocked: `INSUFFICIENT_ACCESS_OR_READONLY` (staff owns the record) |

Two timecards were used (`TCH-12-08-2026-058838`, `-058839`), both deleted; the week is empty again (SOQL and
the Time Entry tab). Nothing was approved.

What each working option needs:
- b: only the run's role, and staff must be able to run anonymous Apex (it can in this sandbox; which permission
  grants it was not read: no View Setup). The approval history shows a recall, like the UI's Recall.
- c: the manager's login during a staff run, and the approval history shows a rejection (a rejection email may go
  out).
- Each Submit probably emails the approver (Ellery); it matters if UC-01 submits in every pass.

## Next

The user decided (2026-12-08) to keep `passes.py` as it is for now: no code until the team answers the question in
`../project/team-questions.md` (Author Apex for the test users, or b vs c). Then the cleanup becomes: scan the week;
Saved and Rejected → delete; Submitted → recall (b) or reject (c), re-read, delete; Approved or anything else → stop.
For a precondition (a Submitted timecard for UC-09/UC-11) the server can create and submit through the API as above.
