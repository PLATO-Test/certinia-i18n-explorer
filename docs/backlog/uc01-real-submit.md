---
worth: yes
added: 2026-12-08
---
# UC-01 stops before Submit: a Submitted timecard cannot be cleaned yet

The team's UC-01 (`../project/timesheet-localization-use-cases.md`, steps 1-2-4-6-7) ends with a real Submit
and checks the confirmation and the Submitted status. For now UC-01 runs without Submit (decision 2026-12-08).

Why: a run has two passes in the same week. After the EN pass the week would hold a Submitted timecard, and the
cleanup before the FR pass only deletes Saved ones. To submit for real, the cleanup must recall a Submitted
timecard (Submitted → Saved) and then delete it, through the API, as staff.

To find out first (read only): how Submit works in this org (a Salesforce approval process on
`pse__Timecard_Header__c`: `ProcessDefinition`, `ProcessInstance`; or Certinia's own logic), whether staff can
recall through the API (`/process/approvals`, action `Removed`, or what Certinia's Recall does). Then, with the
user's OK, try it once on one timecard of staff in the current week. If recall through the API is not possible,
options: the agent recalls in the UI at the end of each pass (UC-09 covers Recall anyway), or the team decides.
