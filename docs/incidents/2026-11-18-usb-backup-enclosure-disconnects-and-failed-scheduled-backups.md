# Incident Report: Intermittent USB Backup Enclosure Disconnects and Failed Scheduled Backups

**Date of Incident:** 2026-11-18 to 2026-11-28

**Date of Report:** 2026-12-12

**Reconstructed:** 2026-12-12 (not written up at the time; rebuilt from the system journal, shell history, Arcane backup records and Grafana alert history)

**Status:** Mitigated

**Severity:** Medium

**Services Impacted:** Backup storage (dual-drive, LUKS-encrypted USB enclosure backing the SeaweedFS S3 target for Docker volume backups); Arcane scheduled backups

---

## 1. Executive Summary

The dual-drive USB enclosure dropped off the USB bus ten times between 2026-11-18 and 2026-11-28, failing scheduled backups and leaving the drives unmounted until a reboot. The first cluster coincided with the Gitea database incident and narrowed its restore points (see the Gitea incident report). Disabling the UAS driver was followed by fewer drops, and disabling USB autosuspend by none in the 14 days since. The mechanism was not isolated: both changes coincided with reboots, and the first with a kernel update, so the improvement cannot be firmly attributed to either.

## 2. Timeline of Events

Times come from the system journal unless noted.

* **[11-18, ~21:00]** - Last good scheduled backups before the incident (Arcane).
* **[11-18, 23:23]** - First `USB disconnect` on Bus 2, Port 1. The enclosure re-enumerates within a second. Kernel `.38`, UAS driver.
* **[11-19, 14:34 (two), 17:26, 17:44]** - Four more disconnects. Buffer I/O errors precede the first of these. The host reboots between them (kernel `.39`).
* **[11-19, 21:07-21:53]** - All scheduled backups fail (0 B); the S3 target is unreachable (Arcane).
* **[11-20]** - S3 reachable again; Gitea restore attempts (separate report); scheduled backups succeed at 21:00. Kernel `.41` installed at 23:22.
* **[11-21, 00:34]** - Sixth and last disconnect under UAS.
* **[11-21, 06:49-06:58]** - `usb-storage.quirks=174c:55aa:u` added to the boot command line. The first reboot (06:53) ran without it because the config had not yet been written; the second (06:58) has it, and the journal confirms `UAS is ignored for this device, using usb-storage instead`. Kernel `.41`.
* **[11-21 to 11-27]** - Six days without a disconnect.
* **[11-27, ~10:27]** - Host stops abruptly (unclean journal, no precursor logged, cause not recorded). Next boot 11:17.
* **[11-27, 11:36 and 16:12; 11-28, 03:30]** - Three disconnects with the quirk active. The Grafana alert shows the drives absent from about 11:58 on 11-27 until the 11-28 12:03 reboot; scheduled backups fail.
* **[11-28, 16:36]** - Fourth disconnect with the quirk active. Drives absent until the 21:46 reboot.
* **[11-28, 21:46]** - Boot with `usbcore.autosuspend=-1` (added by hand at the boot menu), made persistent on 11-29 at 07:24.
* **[11-29 to 12-12]** - No disconnects. Scheduled backups clean from 12-05 onward (Arcane).

## 3. Root Cause Analysis

**Observed failure:** An ASMedia SATA-to-USB bridge (`174c:55aa`, ASM1051E/1153E) in a dual-bay enclosure dropped off the bus, taking both drives with it. Each disconnect was followed by re-enumeration at SuperSpeed within 0 to 10 seconds. No USB, xHCI or SCSI error-handling messages (aborts, resets, timeouts) preceded any of the ten. Buffer I/O errors preceded one.

**Leading hypothesis (not a conclusion):** Both the UAS driver and USB autosuspend contributed. All six disconnects up to 11-21 occurred under UAS. Four more followed under `usb-storage`, which fits a partial improvement from the driver change, and none have occurred since autosuspend was disabled.

**Confounding factors:**
- Kernel `.41` was installed on 11-20 and first booted on 11-21, the same morning as the UAS change.
- Each change coincided with a reboot, and a reboot alone may clear an enclosure state.
- The drops are bursty. Six quiet days occurred before any change, and under the UAS change alone, so 14 clean days is longer than any earlier quiet stretch but not decisive.
- A hard stop of the host immediately preceded the 11-27 cluster.
- The enclosure's own `power/control` setting was already `on` when checked, so if autosuspend matters it acts elsewhere in the USB path.

**Considered, not supported:** A write-load cause following the SeaweedFS rollout on 11-16. No evidence of command stalls was logged, and disk metrics from the period are no longer retained, so the theory could not be tested.

**Contributing factor 1: stuck mappings.** After a drop the drives re-enumerated as new devices, but the LUKS mappings and mounts stayed dead. `systemd-cryptsetup` could not close a mapping while its filesystem was busy (`Device or resource busy`), leaving a ghost `/dev/mapper/` device that blocked reopening under the same name. A reboot cleared it. This is why outages lasted hours, not seconds.

**Contributing factor 2: no alerting.** Nothing watched for the drives disappearing, and Arcane has no alert for failed backup jobs, so the 11-19 outage was found only when the backups were needed.

## 4. Remediation and Recovery

* **Triage:** SMART data clean; USB `power/control` already `on`; no recent updates at the time. Identified the bridge with `lsusb -t`.
* **Execution:** Added `usb-storage.quirks=174c:55aa:u` (11-21) and `usbcore.autosuspend=-1` (11-28, persistent 11-29) to the boot command line. For a drop without a ghost mapping, closing and reopening the LUKS mappings recovers the drives; otherwise a reboot.
* **Verification:** The journal confirms the quirk on every boot since 11-21 06:58. No disconnects in the 14 days since 11-28, and nightly scheduled backups succeed.

## 5.1 Addendum: Monitoring Ingestion Failures

**Appended: 2026-12-12**

While building the Grafana alerts, Alloy's pushes to Prometheus and Loki over Traefik TLS failed with `context deadline exceeded`. Prometheus was resolving to the wrong container IP because it sat on multiple Docker networks, so an explicit `traefik.docker.network` label was added to it, and Loki's Traefik labels were corrected. Ingestion stabilised afterwards.

## 6. Lessons Learned & Action Items

**What worked:** Reading the journal boot by boot made the sequence of changes and their effects visible, and the Grafana alert detected the later drops promptly.

**What failed:** The backup target could go offline unnoticed, a drop became an hours-long outage because the mappings did not recover on their own, and the two mitigations were applied together with reboots, which makes the result hard to attribute.

**Note on the alert:** `USB Devices Disconnected` treats missing metrics as zero devices, so it also fires when the host or Prometheus is down (for example 11-27 at 10:58, during the host stop).

- [x] **Completed:** Disabled UAS for the enclosure (2026-11-21).
- [x] **Completed:** Disabled USB autosuspend (2026-11-28, persistent 2026-11-29).
- [x] **Completed:** Grafana alert `USB Devices Disconnected` (stateful, fires when fewer than two backup devices are mounted) delivering to Discord.
- [x] **Completed:** Grafana alert `Storage Capacity Low` (under 10% and under 10 GB free), delivering to Discord.
- [x] **Completed:** Fixed Prometheus and Loki ingestion through Traefik.
- [ ] **Pending:** Alert on failed scheduled backups via Loki log parsing, since Arcane has no native alert.
- [ ] **Pending:** Tune `Storage Capacity Low` for the separate drive currently triggering it.
- [ ] **Pending:** If a drive drops again, record the time, the boot's kernel command line and any recent reboot or update, to separate the UAS and autosuspend hypothesis from the kernel and reboot confounds.
