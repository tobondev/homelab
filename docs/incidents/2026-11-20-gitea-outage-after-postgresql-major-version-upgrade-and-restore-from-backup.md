# Incident Report: Gitea Outage After Unintended PostgreSQL Major Version Upgrade, Restored from Backup

**Date of Incident:** 2026-11-20 (recovery); contributing backup failures began 2026-11-19

**Date of Report:** 2026-12-12

**Reconstructed:** 2026-12-12 (incident was not written up at the time; rebuilt from Arcane backup records and operator recollection, so some times are approximate)

**Status:** Resolved

**Severity:** Medium

**Services Impacted:** Gitea (primary Git remote and CI/CD control plane)

---

## 1. Executive Summary

The PostgreSQL image behind Gitea moved from major version 18 to 19, after which Gitea no longer saw its existing database. A dump-and-rebuild repair attempt then overwrote the working database copy, and because the scheduled S3 backups had been failing silently since 2026-11-19, finding a usable restore point took roughly five hours of restore attempts. Service was restored from the 2026-11-18 backup. No repository data or issues were lost; runner history may have been.

## 2. Timeline of Events

Times are approximate and taken from Arcane backup records unless noted.

* **[11-18, ~21:00]** - Last good scheduled backups before the incident.
* **[11-19, 21:07-21:53]** - All scheduled backups fail (0 B). The S3 backup target, hosted on USB-attached storage, was unreachable. Not noticed at the time (see Root Cause, factor 2).
* **[11-19 to 11-20, time unknown]** - PostgreSQL image moves from 18 to 19. Gitea comes up with an empty database and no Authentik login option; Gitea is also unreachable at its Traefik URL.
* **[time unknown]** - Dump-and-rebuild attempt against a clean database. The original database files are deleted and the manual `.bak` copy overwritten. Volume backups are not affected.
* **[11-20, 16:38]** - First pre-restore safety snapshot recorded; restore attempts begin.
* **[11-20, 16:38-21:39]** - Eight PostgreSQL restore attempts. Each restored volume boots into an empty database.
* **[11-20, 21:00]** - Scheduled backups to S3 succeed again.
* **[11-20, after 21:39]** - Valid database located and restored from the 2026-11-18 backup. Gitea functional.
* **[11-27 to 11-28]** - Second round of failed scheduled backups as the enclosure dropped off the bus again (separate report). No drops since 11-28.

## 3. Root Cause Analysis

**Primary cause:** An unintended major-version change of the PostgreSQL image (18 to 19) against a volume holding a version 18 data directory. The image's data directory location changed between majors: the data remained under the volume's `18/` directory while the data directory the new container read was empty, so it initialised a fresh cluster. This is also why each restore appeared to succeed but booted into an empty database.

**Contributing factor 1: repair attempted on the only working copy.** The database was dumped and rebuilt without first copying the volume. The original files were deleted and the only manual `.bak` copy overwritten, so a failed attempt destroyed the one working state. The scheduled volume backups were unaffected, which is what made recovery possible.

**Contributing factor 2: silent backup failure.** The backup target, an S3 service on USB-attached storage, dropped off the bus (the enclosure dropped off the USB bus; mechanism not isolated, see the separate USB report). Backups failed for a night with no alert, which narrowed the available restore points to 2026-11-18.

**Contributing factor 3: restores misread as failing.** Because restored volumes booted into an empty database, each attempt looked like a bad backup, prompting further attempts instead of a check of where the container was reading data.

## 4. Remediation and Recovery

* **Triage:** Confirmed Gitea listening on its port and reachable from Traefik; the routing and certificate failure (404s, Let's Encrypt rate limiting, DNS-01 zone errors) was a separate thread. Root cause: a variable in `traefik.yml` (the ACME email) that did not resolve. Fixed by hard-coding the value, which is not sensitive.
* **Execution:** Located the valid database under the volume's `18/` directory and restored from the 2026-11-18 backup. Arcane's pre-restore safety snapshots meant each attempt was reversible.
* **Verification:** Login through Authentik works and repositories are present. The GitHub mirror push was not exercised (no new commits to push); its token remains configured.

## 5. Lessons Learned & Action Items

**What worked:** Volume backups restored the service with no loss of repository data, and Arcane's automatic pre-restore snapshots made repeated attempts safe.

**What failed:** The backup target could fail unnoticed, a repair was attempted on the only working copy, and the image tag allowed a major-version change.

- [ ] **Pending:** Keep the PostgreSQL image pinned to a specific major version, with a comment in the compose file explaining why (the data directory layout changes between majors).
- [ ] **Pending:** Alert on failed scheduled backups (Discord), not only on drive disconnects.
- [ ] **Pending:** Before any database repair, copy the volume first.
- [x] **Completed:** Alert on USB backup drive disconnects (Grafana to Discord). Fired on the 11-27 drop.
- [x] **Completed:** Disabled UAS and USB autosuspend for the affected enclosure (see the USB report); scheduled backups clean since 2026-12-05.
- [x] **Completed:** Backup restore exercised in practice.
