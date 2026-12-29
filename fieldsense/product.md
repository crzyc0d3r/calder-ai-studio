# FieldSense

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**App launcher** → FieldSense

**Which valve kit should the technician bring?** Hotel 07 reports low water flow. The ticket still lists an older machine. Check the replacement’s serial number before you reserve a part and schedule a visit. [View the service ticket screenshot](../docs/screens/fieldsense.png).

## Try the replacement case

1. Start at **Meridian Hotel 07**. Switch between **Equipment** and **Valve detail**. The original machine takes Kit A. Four are in stock.
2. Choose **Scan replacement**. Check that the serial changes to `CC-07-2271`. Open the bulletin beside the part to see why revision B needs an 18 mm inlet.
3. Try **Ask agent** with “Which valve kit fits CC-07-2271?” Check the source it cites against the bulletin.

**Check your result.** The screen should show **Valve Kit B** and **Kit unavailable**. Even with four Kit A units on hand, the dispatcher cannot book a visit with the wrong part.

![The replacement serial changes the required part and leads to a depot transfer before dispatch](docs/architecture.svg)

## Finish the visit

1. Select **Request Kit B**, then **Receive Kit B** to simulate a transfer from central stores.
2. Pick an available technician and time. Choose **Approve dispatch** to reserve the kit and slot together. Before logging a test, you can choose **Cancel booking and release kit**.
3. Enter a **Technician service note** such as “Replaced the inlet valve and checked both heads.” On this first Hotel 07 visit, select **Passed** and **Sign and close work order**.
4. Check **Asset history** for the signed visit and **Activity** for the changes. **Reset demo** restores all three sites and clears the visit evidence. The activity log remains.

## Test cross-site dispatch and escalation

Try each example from fresh sample records.

- **Shared stock and calendar.** At Hotel 07, keep the original serial and approve the first appointment. Switch to Hotel 11. Only three Kit A units remain and Jo Reyes is busy. The calendar offers the next qualified technician. Cancel the unstarted Hotel 07 booking to release both resources.
- **Missing stock.** Hotel 03 starts with the replacement model. Request and receive the right kit before booking. The parts register and appointment options follow the selected hotel.
- **Failed test.** At Hotel 11, book a visit. Enter **41** and **50** mL for the simulated ten-second test, then choose **Log test**. Each head meets the 40–60 mL target, but the difference of 9 mL exceeds the 8 mL limit. Enter a note, choose **Sign and escalate**, then **Open senior follow-up**. Book Noor Lee with a fresh kit. Test **41** and **49** mL, sign the passing result and compare both visits in **Asset history**.

Hotels 03 and 11 require measured results. On the first Hotel 07 visit, **Measure both heads** replaces manual pass or fail once you log a reading. The latest reading controls sign-off. Earlier readings remain visible.

## Try a nameplate photo

Before booking, choose **Read photo → Save sample plate as PNG**. Select **Choose a nameplate photo** and load that PNG. Check the decoded number and choose **Verify serial** to apply it.

The browser reads a level, clearly printed Code 39 barcode on a JPEG, PNG or WebP image under 8 MB. Three horizontal scan lines must agree on one serial such as `CC-07-2271`. The image stays in the browser. The server checks the serial against the sample site register.

## Scope and checks

These are simulated visits. FieldSense checks the revision, part, stock and technician qualifications again when booking. Sign-off uses the technician named on the booking. There is no live calendar, warehouse connection, identity check, external escalation or equipment control. The sample thresholds apply only to this demo.

For developers, run `python -B -m unittest fieldsense.test_product` from the repository root.
