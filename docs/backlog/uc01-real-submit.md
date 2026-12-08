---
worth: yes
added: 2026-12-08
---
# UC-01 stops before Submit

The team's UC-01 (`../project/timesheet-localization-use-cases.md`, steps 1-2-4-6-7) ends with a real Submit
and checks the confirmation and the Submitted status. For now UC-01 runs without Submit (decision 2026-12-08).

Why it was blocked: a run has two passes in the same week, and the cleanup before the FR pass only deleted Saved
ones. Since 0.8.0 (brief 13) the cleanup handles every status (a Submitted one is rejected and deleted, an Approved
one adjusted to Canceled), so the cleanup is no longer the blocker. Whether UC-01 itself submits stays the user's
decision; each Submit leaves an email to the approver and each cleaned Approved one a Canceled record for good.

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

## Approved: no delete, but Adjust cancels and hides it (tested 2026-12-08, brief 12)

Tested live with the user's OK in a future week inside the assignment (2027-06-20 – 06-26), staff's own timecard,
approved by the manager through REST (`/process/approvals`, `actionType: Approve`, the workitem as contextId). The
approved timecard: `Approved`, `pse__Approved__c = true`, `pse__Include_In_Financials__c = true`, locked.

| Try | Result |
|---|---|
| staff deletes it | blocked: `ENTITY_IS_LOCKED` |
| the manager deletes it | blocked: `INSUFFICIENT_ACCESS_OR_READONLY` |
| staff, then the manager, updates it back to `Saved` (`Approved`/`Submitted` false) | blocked: `ENTITY_IS_LOCKED` (both) |
| unlock through anonymous Apex (`Approval.isLocked`/`unlock`) | blocked: "Apex approval lock/unlock api preference not enabled" (an admin setting) |
| **Adjust** in Timesheet Entry (row menu `View Additional Actions` → `Adjust Timecard`, a required `Adjustment Reason`, `Adjust`) | **works**: the original becomes `Canceled` (`Approved`/`Submitted` false, `Include_In_Financials` false) and a `pse__Timecard_Adjustment__c` (`TA-…`, Original = it, New = empty) is created at once, before any Save. The page then shows an `Unsaved` copy; after a reload the week shows "Nothing to see here yet", tiles as an empty week |
| staff deletes the `Canceled` one | blocked: `ENTITY_IS_LOCKED` (the approval lock stays) |

- Adjust is UI only: the page calls `pse.TMTE_AdjustmentsController.adjustTimecard(timecardId, adjustmentReason)`
  (an Aura action); anonymous Apex cannot call it ("Type is not visible"). The managed package's only global
  timecard API (`pse.PSATimecardService`: `submit`, `save`) has no adjust, recall or unapprove.
- The page's config for staff: `canAdjustTimecards: true`, `timecardStatusesForAdjustments: ["Approved"]`,
  `timecardEditStatusValues: ["saved", "rejected"]`, `showRecallOnTimecards: true`. Adjust was offered on a future
  week (the guide's "until next Monday" was not enforced there).
- Certinia's docs (2026.1, "Timesheet Entry: edit timecards"): an adjustment cancels the existing timecard;
  canceled timecards are not displayed in Timesheet Entry.
- A new Saved timecard (header + task time, API) can be created and deleted in a week that holds a Canceled one.
  Not tested: Save of the adjusted copy (the new timecard's status), and the UI's own Save next to a Canceled one.
- Left in the org for good (hidden in the UI): `TCH-12-08-2026-058842` (`aHWAq0000001pZxOAI`, Canceled, week
  2027-06-20), `TA-00000094`, its Approved `ProcessInstance` `04gAq00000269ibIAA`. The cleanup in `passes.py` as it
  is would stop on it when that week is current; the new cleanup skips Canceled.

## Next

Built in 0.8.0 (brief 13). The user decided (2026-12-08, after brief 12): before each pass the server cleans staff's week in every status.
Saved and Rejected → delete; Submitted → the manager rejects through REST (option c), then staff deletes;
Approved → the server runs Adjust in the UI (Canceled is fine); Canceled → skip; anything else → stop. The
implementation is brief 13 (`../project/briefs/13-cleanup-all-statuses.md`); this item stays until UC-01 submits (the user's decision).
For a precondition (a Submitted timecard for UC-09/UC-11) the server can create and submit through the API as above.
