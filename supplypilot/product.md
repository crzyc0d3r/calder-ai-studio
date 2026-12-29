# SupplyPilot

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**App launcher** → SupplyPilot

**Can the last two machines reach their hotels by noon?** The supplier’s delayed shipment arrives at 14:10. Two spare machines are available in San Jose. Choose a route to Hotel 11 in San Francisco and Hotel 12 in Oakland. All times are Pacific. [View the dispatch desk screenshot](../docs/screens/supplypilot.png).

## Explore the planning desk

1. Set **Road conditions** to **Supplier delay** and **First stop dwell** to **0 minutes**. Dwell is extra unloading time at the first hotel. It delays the second delivery only.
2. Under **Freight options**, compare the final arrival of each route. The \$95 consolidated run finishes at 13:05. The \$275 express finishes at 10:45. The \$185 Peninsula loop finishes at 11:20.
3. Select **Peninsula loop**. Check that the van reaches San Francisco at 10:30 and Oakland at 11:20. Try **Ask agent** with “Which freight route meets the deadline?” and compare the cited rates with the desk.

**Check your result.** The least expensive route that meets both deadlines costs **\$185**. Leave the order unreserved to experiment with road conditions, or [dispatch the van](#work-a-disruption).

![SupplyPilot checks stock and delivery times before reserving a route and confirming each stop](docs/architecture.svg)

## See what changes the decision

Move the dwell slider to preview the route comparison. Release it to save the change. A new stock or traffic condition invalidates the previous approval.

| Road conditions | Extra dwell | What to expect |
| --- | --- | --- |
| Supplier delay | 45 minutes | The \$275 East Bay express visits Oakland first and finishes at 11:30. The Peninsula loop misses noon by five minutes. |
| US-101 closure | 0 minutes | Express adds 15 minutes and a \$55 surcharge. The \$330 fare needs approval. |
| Bridge works | 15 minutes | Express finishes exactly at noon. The \$310 fare needs approval. |
| Bridge works | 20 minutes | Every route misses noon. Choose **Escalate to buyer** or change the plan. |

Select **Allocate elsewhere** to let a competing order take both units. Booking becomes unavailable. **Release test hold** returns both units.

## Work a disruption

1. Return to **Supplier delay** and zero dwell. Select **Peninsula loop → Reserve 2 units for \$185**. You can cancel the reservation until dispatch.
2. Choose **Dispatch van → Report road incident**. Waiting costs \$385 including projected late charges. Taking I-280 costs \$255. Take I-280 and confirm **H11** delivery.
3. Choose **Report road incident** again. A Bay Bridge closure threatens the next stop. Compare waiting with the San Mateo Bridge detour. Request approval, choose **Simulate supervisor approval**, then take the diversion. The first delivery time stays fixed.
4. Confirm **H12** delivery at 12:10. Choose **Download manifest**. The CSV should show **\$380 freight** and **\$50 late charges**. Check **Activity** for the decisions, newest first.

## Decision rules

- The planner can approve up to \$300 in freight, including detours and surcharges. Higher fares require approval for that exact quote.
- Each remaining leg can have one incident. Resolve it before confirming delivery. Delays affect only unfinished stops.
- Each late hotel incurs \$50 per started 15-minute interval after noon. A projected charge becomes final when you confirm delivery.

**Reset demo** restores the sample order and keeps its activity log. The map, stock, traffic, rates and supervisor role are simulated. Only the planner changes the case. The demo has no live vehicle tracking, external carrier or payment connection.

For developers, run `python -B -m unittest supplypilot.test_product` from the repository root.
