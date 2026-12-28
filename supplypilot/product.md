# SupplyPilot

Two machines for Meridian Hotels are due at noon. The regular truck arrives at 14:10. SupplyPilot checks local stock and carrier terms, compares alternate routes, and lets a planner book and track a replacement transfer to Hotel 11 in San Francisco and Hotel 12 in Oakland.

![Dispatch checks, freight selection and delivery confirmation](docs/architecture.svg)

## Explore the planning desk

Use **Road conditions** and **First stop dwell** under the Bay Area map. Each slider position previews a server-calculated route comparison. Release the slider to save a revision. Extra dwell at the first hotel delays only the second handoff.

| Road conditions | Extra dwell | Expected decision |
| --- | --- | --- |
| Supplier delay | 0 minutes | The $185 Peninsula loop reaches San Francisco at 10:30 and Oakland at 11:20. The $95 consolidated run misses noon. |
| Supplier delay | 45 minutes | The $275 East Bay express visits Oakland first and completes at 11:30. The Peninsula loop would miss noon by five minutes. |
| US-101 closure | 0 minutes | Express absorbs 15 minutes of traffic and a $55 surcharge. Request approval for the resulting $330 fare. |
| Bridge works | 15 minutes | Express reaches the last stop exactly at noon. The $310 fare needs approval. |
| Bridge works | 20 minutes | All carriers miss the deadline. Escalate to the buyer or replan. |

Select **Allocate elsewhere** to simulate another order taking both machines. Booking is blocked and a buyer can review the shortage. **Release test hold** restores both units. A change in stock or planning conditions invalidates any existing approval.

## Work a disruption

1. Start with **Supplier delay** and zero dwell. Reserve both units on the Peninsula loop. A reservation can be cancelled until dispatch.
2. Dispatch the van and choose **Report road incident**. Waiting would cost $385 including projected charges. The I-280 bypass costs $255 including the detour. Select the bypass and confirm Hotel 11.
3. Report the Bay Bridge closure before Hotel 12. Compare the projected charges for waiting with the San Mateo Bridge diversion. Request approval, simulate supervisor review, then accept the diversion. The confirmed Hotel 11 time stays fixed.
4. Confirm Hotel 12 at 12:10. Download the CSV manifest to verify $380 in freight and $50 in late charges. **Activity** lists decisions in reverse chronological order. **Reset demo** restores the sample order and retains its activity trail.

## Decision rules

- The server ranks on-time offers by cost. Freight above $300 requires a simulated local supervisor decision tied to the quote. Once dispatched, each open leg can encounter one incident. The server blocks delivery until the planner resolves it.
- Waiting and diverting affect the remaining stops. Each hotel past noon incurs $50 per started 15-minute interval. The desk separates projected charges from charges recorded on confirmation.
- The evidence view checks depot availability, road conditions, arrival times, approval and delivery records. Ask the agent “When do I need supervisor approval?” or “How are late charges assessed?” The planner controls all changes.

The order, costs, traffic, times, carrier rates, supervisor review and receiving events are synthetic. The original map is schematic. The demo has no GPS feed, external carrier, payment integration or separate supervisor identity.

Run `python -S -B -m unittest test_product` from this directory to exercise schedule boundaries, approval invalidation, route changes, delivery order, charge accounting and compatibility with earlier saved records.
