# CLAUDE.md

## Current focus: `challenge/`

Work **only inside `challenge/`** unless explicitly told otherwise. `lab/` and `site/` are
reference material (the WAF edge-to-app lab and its companion site) — read them for context,
don't modify them.

- `challenge/` is a hands-on CTF for students: a deliberately vulnerable enterprise app
  ("Acme Expenses") behind Front Door + App Gateway WAF_v2, with SAML login via an Entra ID
  enterprise app. Built with Terraform on Azure.
- `challenge/` is **gitignored and must never be committed or pushed** — it contains flags,
  solutions and intentionally vulnerable code.
- Azure tenant: Cybersteps GmbH. Students are members of the `Students` Entra group.
- Match the lab's conventions: azurerm `~> 5.0`, a `prefix` variable (2–11 lowercase chars),
  one resource group per deployment, destroy the same day.

---

## Second workstream: `lab/` + `site/` (owned by the *lab* Claude session)

A separate Claude session owns `lab/`, `site/` and `instructor/`, and **never reads or edits
`challenge/`** (or `challange/`). The challenge session should keep treating `lab/` and `site/` as
read-only. Each session updates only its own section of this file.

**Goal:** a 1-hour, on-the-spot lab, "Cyber Security Demo Web". One `terraform apply`
(~10–15 min, during the intro) deploys everything. Then four phases, each a one-line toggle in
`terraform.tfvars` plus `terraform apply` (~1 min):

1. `waf_enabled = false`: the gateway is a plain proxy, and SQLi/XSS/traversal work.
2. `waf_enabled = true` (Detection): attacks still work and get logged to Log Analytics.
3. `waf_mode = "Prevention"`: 403s.
4. Custom rules: `blocked_ips`, `allowed_ips` (whitelist), `blocked_countries`,
   `rate_limit_per_min`, `block_scanners`.
DNS: no domain (user decision). The "DNS layer" is the gateway public IP's free Azure name
(`*.cloudapp.azure.com`).

**Design choices (user-requested: simplest, cheapest, nothing private):** the app (ACI) stays
public the whole time, so direct (never protected) and through-the-WAF can be compared. The VNet
is only for the gateway. WAF_v2 autoscale min 0, DRS 2.1, and one RG per team
(`<prefix>-waflab-rg`). About $0.50/h per team. Every tagged resource ignores the `created-on`
tag that an Azure Policy stamps on (otherwise each apply touches the gateway).

**Layout:**
- `lab/terraform/`: `main.tf` (everything), `terraform.tfvars.example` (the phase guide),
  `app/app.py` (a stdlib Python app with an attack console UI), `lab.sh` (toolbox: check / urls /
  attack / flood / myip / logs). The app and `site/index.html` are mounted into the ACI through a
  secret volume, and the guide is served at `/guide`. Editing either replaces the container.
- `site/index.html`: the student guide (deploy, phases, expected-results matrix, KQL playbook,
  log decoder, resources, instructor setup).
- `instructor/portal-playbook.html`: an instructor-only run sheet of portal toggles. It's
  **gitignored** and not served by the app.
- Inline JS in the app and the guide must write `<\/script>`, never `</script>`, inside strings
  (the XSS example once broke both pages).
