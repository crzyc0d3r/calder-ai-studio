# FieldSense

A dispatcher at Calder Coffee receives a low-flow ticket from the lobby bar at Meridian Hotel 07. The ticket points to an older machine. A replacement at the site takes a different valve kit. A fresh scan can prevent a wasted visit.

![A replacement nameplate leads to a revised kit, a depot transfer and a qualified technician.](docs/architecture.svg)

## Try the replacement case

1. Compare **Equipment** and **Valve detail**. The original unit takes Kit A and the depot has four.
2. Choose **Scan replacement** to load a sample serial, or choose **Read photo**, save the sample PNG and select it as a nameplate photo. Verify the decoded serial before applying it.
3. Open the bulletin beside the part. Revision B needs an 18 mm inlet. **Ask agent** can retrieve the matching service evidence. Try “Which valve kit fits CC-07-2271?”
4. Select **Request Kit B**, then **Receive Kit B** to simulate a matching transfer. The dispatcher can now pick a qualified technician and approve a booking. Canceling returns the kit.
5. Enter a service note and a flow test result. A pass closes the visit. A failure escalates it for review. Open **Activity** to inspect the visit log and use **Reset demo** to restore the original records.

## Test cross-site dispatch and escalation

- Approve the first appointment at Hotel 07. Switch to Hotel 11. The shared depot now has three Kit A units and Jo Reyes is busy. The calendar offers the next qualified technician. Cancel an unstarted booking to release its slot and kit across the queue.
- Hotel 03 starts with the replacement model and no compatible stock. Request a transfer and confirm its matching receipt. The supplier register and available slots follow the selected hotel.
- Hotels 03 and 11 require measured results. Try a ten-second simulation of 41 and 50 mL. Both heads are inside the 40–60 mL band but their spread exceeds 8 mL. Sign the failed result and open a senior follow-up. The next appointment needs a fresh kit, Noor Lee and new measurements. Try 41 and 49 mL. **Asset history** retains both visits, tests and technician notes.
- The first Hotel 07 visit accepts a manual result. Recording either head pair makes the measured test binding for that visit. Repeating the test preserves earlier readings. **Reset demo** restores all three records and clears visit evidence while retaining the activity log.

## Scope and checks

The original Code 39 reader samples horizontal scan lines in the browser. It accepts one level, clearly printed Calder serial in the format `CC-07-0000` on a JPEG, PNG or WebP under 8 MB. Three scan lines must agree before the operator can submit the serial. The image stays in the browser. The server verifies the submitted serial against the synthetic site register.

The dispatch policy checks revision, part, stock and qualifications independently of manual search. A kit and technician slot are reserved in one work-order change. Sign-off records the name from that booking. The three-site schedule and test thresholds are fictional. There is no live calendar, warehouse, identity verification, external escalation or equipment control.

Run `python -B -m unittest test_product` inside this directory to exercise the dispatch rules.
