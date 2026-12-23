# USB protocol fuzz workbench
> **语言 / Language:** [中文](usb_fuzzing.md) · English

FD21C's fuzz engine follows the architectural approach of `umap2` and `Kitty`: each test case runs in its own process and keeps a complete `.jsonl` capture, and it supports balanced cross-stage polling, custom Stage editing, resume-from-breakpoint, and single-case replay.

## Three mutation modes

| Mode | How it works | When to use |
|---|---|---|
| **`stage` (recommended)** | Extracts from the baseline trace every stage, occurrence (`occ`), and `wLength` of the target host's real requests; automatically skips invalid fields that would be truncated for exceeding `wLength`, and schedules them with balanced per-stage polling | Most target-host testing; highest precision and fastest coverage |
| **`model`** | Field/structure/grammar/protocol models based on the descriptor object tree (including BOS, Device Qualifier, UTF-16LE, HID Grammar, MSC CSW/SCSI) | No baseline recording needed; hits structural malformations and protocol boundaries directly |
| **`legacy`** | The classic fixed regression set of 15 cases | Quick smoke test of the board and target link |

## Key workflow features

- **One-click probe of host-supported classes (`host_scan.py`)**: emulates HID, MSC, CDC-ACM, and Vendor devices in turn to probe which class drivers are active on the target host; click a result chip to set it as the test target.
- **Interactive Stage editor**: in `04 Fuzz workbench → Step 2`, open **`View / Edit Stage`**. It supports enabling rows via checkboxes in a table, editing `occ`, filtering by field name, reordering, or switching to the JSON source (saved as `stages.json` inside the project).
- **Real-time dynamic coverage map**: the trunk shows only the real protocol topology by default, and each executed case automatically grows the corresponding field leaf node and, on demand, a `string` node; click any node to filter the result table in sync, and click a color block on the bottom timeline to jump straight to that case's raw packets.
- **Distinguishing host sleep from a real crash**:
  - When even the **normal baseline liveness probe** cannot enumerate after an anomalous case, and that case did interact with the host, it is logged as a real anomaly (`probe-dead` / `power-loss`);
  - When the target phone/host has already gone to a dark-screen sleep before a case starts (`setups=0`, `resets=0`, and only `usb.suspend` received, with no mutation packet sent), the system marks it as **`host-suspended`** (yellow) and shows a pause prompt, to avoid falsely reporting a crash.
- **Resume-from-breakpoint and single-case replay**: after a large test run is interrupted, click **`Resume from breakpoint`** to continue automatically from the unfinished cases; click **`Replay this case`** in any case's details or on a crash card to reproduce a single case precisely.

## Kitty-style project report

Whether or not this run triggers a crash, when it finishes it automatically runs `scripts/fuzz_report.py` to generate `report.json` and `report.md`, which include a conclusion banner, four KPIs, the protocol coverage matrix, anomaly evidence, and a per-case packet appendix.
