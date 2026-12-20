# HIMAKAVACH walkthrough

Allow about 2 minutes 40 seconds. Use fictional examples throughout. For the local demo run `python run.py --fresh` from an activated virtual environment, then open [the signed entry point](http://127.0.0.1:8080/). Use daytime hours in India (07:00–21:00 IST) so P2 dispatch is active.

| Time | Show |
| --- | --- |
| 0:00–0:20 | In **NGO console**, open **Stale / unverified** or **Source details**. Show the TEST label and the forecast status. The offline fixture is synthetic. Search for `014` to show the original P4 rank, then clear the search. |
| 0:20–0:40 | Select **Parent check-in** and send “The power is out and my heater is broken.” The response should highlight both phrases. Immediately switch to **Priya’s view** and choose **I’m handling it**. |
| 0:40–1:05 | Open **NGO console**. HH-014 now ranks first with 87 points under the TEST warning. Change volunteer capacity and point out the line. Open **Why?** and show the rule, weight contributions, unconfirmed evidence and the separate dropped-field example. |
| 1:05–1:30 | Without confirming resolution, watch Priya’s activity move through the closure and backup timeouts to **Visit needed**. Each wait lasts about 20 seconds. With AWS, show the Standard execution graph and reopen the first signed family link to see the late-click message. Locally show the activity log and the automated HTTP 409 test instead. |
| 1:30–2:05 | Reopen **Why?** for HH-014, create a volunteer link and choose **Open handoff**. Before claiming, the contact details are hidden. Claim the visit and show the fictional address, evidence, approved checks, restrictions and expiry. |
| 2:05–2:40 | Select **Completed · all issues confirmed resolved** and submit. The private card closes. Return to **Priya’s view** to show the outcome and audit history. The queue can return the household to P4 after this human confirmation. |

For an immediate referral, repeat with a new roster and choose **Request NGO now** in Priya’s view. For the local late-click check run `python -m pytest -q tests/test_flow.py::test_closure_timeout_and_late_click`. Use [the deployment guide](aws/README.md) for real Step Functions evidence. Do not record the token in the link field or the execution input.
