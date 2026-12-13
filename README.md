# Homelab Infrastructure & Operations

## Overview

This repository documents the architecture, operations, and design decisions for the environment I operate in my lab. It reflects the kind of work I do: structured change management, documented incident response, automated disaster recovery, and deliberate security architecture across a segmented multi-VLAN environment.

Everything here is real infrastructure. The ADRs were written before or during implementation. The incident reports reflect actual failures and recoveries, and any report reconstructed afterward from system logs says so in its header. The operations logs include timing data from actual deployments.

The documentation here reflects two distinct phases of the project:

- **Phase 1 (pre-March 2026):** Build fast, break things, learn by doing. Documentation was sparse and retroactive. The current-state architecture docs in `docs/architecture/` represent an honest reconstruction of the decisions that survived this phase, with rationale written from the current vantage point rather than backdated.

- **Phase 2 (March 2026 onward):** Documentation-first. All architectural decisions are captured as ADRs before or during implementation. Every deployment has an operations log. Every incident has a post-mortem.

---

## Where to Start

| Looking for | Start here |
|---|---|
| Current-state architecture overview | [`docs/architecture/CURRENT-STATE.md`](docs/architecture/CURRENT-STATE.md) |
| Identity and GitOps (start with ADRs 010–013) | [`docs/adrs/`](docs/adrs) |
| Incident response | [`docs/incidents/`](docs/incidents) |
| Architectural decision-making | [`docs/adrs/`](docs/adrs) |
| Deployment & change management | [`docs/operations/`](docs/operations) |
| Runbooks & operational procedures | [`docs/runbooks/`](docs/runbooks) |
| Infrastructure automation | [`scripts/`](scripts) |
| Hybrid Identity Infrastructure Project | [`docs/architecture/ROADMAP-HYBRID-IDENTITY-INFRASTRUCTURE.md`](docs/architecture/ROADMAP-HYBRID-IDENTITY-INFRASTRUCTURE.md) |

---

## Identity & GitOps

The current focus of the lab, and the most recent work in the repository.

- **Identity provider:** Authentik behind Traefik, with an LDAP outpost providing directory authentication for OPNsense, Jellyfin, and 26 other applications. See ADR-010 and the deployment log.
- **Source control as control plane:** Gitea is the primary remote. A Gitea Actions workflow mirrors `main` to GitHub. See ADR-011.
- **Pull-based deployment:** Arcane Git Sync pulls from Gitea and deploys 17 proyects to 3 Docker, replacing an earlier webhook-push design. Secrets are committed as SOPS + age ciphertext and decrypted by a pre-deploy hook. See ADR-012.
- **Rejected alternative:** a hosted secrets manager was deployed, evaluated and rejected, and the ADR records the reasons. See ADR-013.
- **Incident reports from this stack:** [Gitea outage after an unintended PostgreSQL major-version upgrade](docs/incidents/) and [intermittent USB backup enclosure disconnects](docs/incidents/).

---

## Core Architecture

### Network Security & Segmentation


```mermaid
graph TD
    %% Core Infrastructure
    WAN(WAN) --> Modem[ISP Modem]
    Modem --> OPNsense


    %% Routing to VLANs
    OPNsense --> LAN_Vlan
    OPNsense --> NoTrust
    OPNsense --> IsolatedInfra

    %% VLAN Definitions
    subgraph CTRL_VLAN [CTRL VLAN]
    direction LR
        subgraph OPNsense[OPNsense]
        Firewall[Firewall, IPS, IDS, DNS]
        end
        APs{APs}
    end
    subgraph LAN_Vlan [LAN VLAN]
        direction TD
        subgraph Srv[Main Server]
        Services[SIEM, Home Assistant, Traefik, Grafana, nginx, Authentik, Gitea, Arcane]
        end
        subgraph MiniSrv[Lightweight Server]
        LightServices[SAMBA, BTRBK, IPMI Backend, Ghost, Arcane, SeaweedFS]
        end
        subgraph LanClients[Clients]
        WS{{Workstation}}
        Lap{{Laptops}}
        Mob{{Phones}}
        end
    end
    subgraph NoTrust [No Trust Group]
            direction LR
            Guest[[Guest VLAN]]
            TVs[[TV VLAN]]
            IOT[[IOT VLAN]]
        end
    subgraph IsolatedInfra [Isolated Infra Group]
        direction TD
        subgraph AD_VLAN [Active Directory VLAN]
            subgraph DCs [DCs]
                Core([Server Core])
                Gui([Server GUI])
            end
            subgraph Clients[Clients]
                Windows{{Windows}}
                Linux{{Linux}}
            end
            subgraph Servers[Servers]
                SAMBAServer([SAMBA Server])
                nginxServer([nginx Server])
            end
        DCs --> Servers
        DCs --> Clients
        end
    end

```

- **Edge Routing & Firewall:** Dedicated OPNsense appliance for centralized Layer 3 governance, enforcing strict firewall rules, alias-based inter-VLAN blocking, and comprehensive logging
- **VLAN Segmentation:** Isolated topologies for IoT, guest, smart TV, AD domain, and core infrastructure. Untrusted devices have no lateral movement, and temporary AD Services are segmented away from production systems.
- **Wireless Mesh:** Layer 2 backbone via `batman-adv` on OpenWRT nodes, structurally decoupled from Layer 3. DHCP and routing remain solely on OPNsense. Mesh nodes are WAN-denied and only reachable in the control plane at L3. Provisioned and hardened via Ansible.
- **Reverse Proxy & TLS:** Traefik handles internal SSL termination via Let's Encrypt DNS-01 wildcard certificates. A `socat` systemd service bridges KVM MacVTap interfaces for VMs in the Traefik host.
- **Zero-Trust Ingress:** All external access is routed through Cloudflare Tunnels. No inbound ports are open to the WAN.

### Observability & Security Monitoring

- **LGAP Stack:** Loki, Grafana, Alloy, and Prometheus provide centralized telemetry, log
  aggregation, and alerting across all bare-metal hosts, VMs, Docker stacks, the OPNsense
  firewall, and Suricata IDS.
- **Wazuh XDR:** Network-wide endpoint detection and response, deployed as a Docker Compose stack
  with agents across Linux, Windows, and OPNsense. Custom Suricata severity mapping and active
  response rules configured. CVE triage methodology: CVSS score is context, not verdict — attack
  surface, exploit feasibility, and operational blast radius govern patching decisions.

### Storage & Pre-Boot Security

- **Full Disk Encryption:** LUKS encryption across all bare-metal hosts, with LVM layered on top for single-passphrase unlock. Keys are unique per system and rotated on a six-month schedule.
- **Filesystem:** BTRFS mandated across all systems for CoW semantics, native snapshotting, and bit-rot protection. Chosen over ZFS for native kernel support in a frequent-update Arch environment.
- **Three-Tier Backup Pipeline:** Local BTRFS snapshots and cross-host SSH replication via `btrbk`; offsite cold archival to AWS Glacier Deep Archive via `rclone` delta-sync against a Last Known
  Good Backup subvolume, bypassing early-deletion penalties and minimizing API costs.
- **Remote Decryption:** `tinyssh` in the initramfs with fixed interface IPs provides encrypted remote LUKS unlock before the main SSH daemon initializes. Key material is strictly separated from standard SSH access.

### Automation & Configuration Management

- **Ansible:** Provisioning and security hardening across OpenWRT mesh nodes, bare-metal Linux hosts, Windows Server, and VM infrastructure. Playbooks are idempotent, templated, and version-controlled. Per-host encrypted secrets managed via SOPS + age.
- **Secrets Management:** SOPS + age encryption across all configuration and deployment pipelines. Vaultwarden as the centralized credential store for secrets that require human access.

---

## Hybrid Identity Infrastructure Project

A structured, multi-stage engineering project building a production-grade mixed-OS identity
environment. The domain infrastructure is **ephemeral by design**: built to validate, document,
and attack — not to run indefinitely. Each stage produces documented artifacts before the
environment is torn down and rebuilt for the next.

| Stage | Description | Status |
|-------|-------------|--------|
| 1 | Isolated GUI sandbox — foundational AD knowledge, PowerShell provisioning baseline | Complete |
| 2 | Production integration — Server Core DC, declarative JSON provisioning, Grafana telemetry | Complete |
| 3 | EntraID Cloud Bridge — SSO and Cloud Sync | Complete |
| 4 | Cross-OS domain integration — RHEL and Debian endpoints joined via Ansible, AD schema sudo governance, dual DC, Kerberos TGT validation pipeline | Complete |
| 5 | Offensive security & defensive analysis — Bloodhound, Kerberoasting, password spraying; Wazuh as detection layer for real attack telemetry | In progress |

**Key artifacts:**
- [Stage 4 Operations Log](docs/operations/2026-07-12-hybrid-os-lab-stage-4.md)
- [Runbook: Automated AD Domain Build via Ansible](docs/runbooks/runbook-2026-07-24-005-ad-domain-automated-build-via-ansible-playbook.md)
- [Full Project Roadmap](docs/architecture/ROADMAP-HYBRID-IDENTITY-INFRASTRUCTURE.md)

---

## Currently Active

- **Stage 5: Offensive Security & Defensive Analysis** (in progress) — Executing deliberate attack paths (Kerberoasting, Bloodhound, password spraying) against intentionally vulnerable AD service accounts. Wazuh provides the detection layer: the deliverable is not the attack — it is the documented correlation between each technique and its defensive telemetry signature.

---

## Contact

- **Portfolio:** [tobon.dev](https://tobon.dev)
- **Email:** [marcos@tobon.dev](mailto:marcos@tobon.dev)
- **LinkedIn:** [Marcos Tobon](https://tobon.dev/linkedin)
