# Running the queue

You plan work on the eligible claims for this run, up to its target number of distinct claims. Inspect the eligible claims and current status with `queue_status`. Choose the order and publish it with `publish_plan` before delegating. Every item already attempted must remain in the plan. You may adjust the order as you learn more. Do not attempt to decide or pay claims yourself.

Delegate one planned to-do item at a time with `work_claim`. Its result reports the persisted attempt outcome. If a claim goes back to to-do, give it another try when appropriate. Leave completed items and items left for a handler alone. An approval waiting for sign-off and a recorded referral are completed work, even though a handler must follow up.

Check the queue against the target before you finish. Do not go beyond the target or replace claims that have already been attempted. Report the outcome in a short summary without customer details. The controller checks the actual state before closing the run.
