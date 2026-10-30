# WAF lab: Cyber Security Demo Web (Terraform)

One Terraform deploys everything: a deliberately vulnerable app, an App Gateway WAF in front of
it, and logs. You then switch the layers on **one toggle at a time** in `terraform.tfvars`.
The student guide is [`site/index.html`](../../site/index.html), and the deployed app also serves
it at `/guide`.

```
user ──▶ DNS (Azure name *.cloudapp.azure.com) ──▶ WAF: App Gateway WAF_v2 ──▶ app: Container Instance
```

## Deploy (start it first, ~10–15 min)

```bash
cd lab/terraform
cp terraform.tfvars.example terraform.tfvars   # set prefix = "yourteam"
export ARM_SUBSCRIPTION_ID=$(az account show --query id -o tsv)
terraform init
terraform apply
```

## The four phases: edit `terraform.tfvars`, then `terraform apply` (~1 min)

| Phase | Toggle | What happens through the WAF URL |
|---|---|---|
| 1 · App | `waf_enabled = false` (initial) | Attacks work: 💥 SQLi, XSS, traversal |
| 2 · WAF watches | `waf_enabled = true` | Attacks still work, but are logged (`./lab.sh logs`) |
| 3 · WAF blocks | `waf_mode = "Prevention"` | 🛡 403 on attacks, normal pages still 200 |
| 4 · Custom rules | `blocked_ips`, `allowed_ips` (whitelist), `blocked_countries`, `rate_limit_per_min`, `block_scanners` | 403 on everything / whitelisted IP skips all rules / flood → 403 |

The direct URL (`terraform output app_url`) is never protected, in any phase. That's the
"lock down your origin" lesson.

## Toolbox

```bash
./lab.sh check     # tools, login, providers, your IP
./lab.sh urls      # current phase + all URLs
./lab.sh attack    # 7 requests, direct and through the WAF: 💥 / ✔ / 🛡
./lab.sh flood     # 150 requests: watch the rate limit
./lab.sh myip      # for blocked_ips / allowed_ips
./lab.sh logs [waf|access|top|trace <TxId>|app]
```

## What gets built (one resource group: `<prefix>-waflab-rg`)

| Resource | Purpose | ≈ cost |
|---|---|---|
| Container Instance (public, 0.5 vCPU / 0.5 GB) | The app (`app/app.py`, stdlib Python) + the guide at `/guide` | $0.02/h |
| VNet + `appgw-subnet` | App Gateway must live in a subnet | free |
| Public IP (Standard) + DNS label | The gateway's front door, `*.cloudapp.azure.com` | $0.005/h |
| Application Gateway WAF_v2, autoscale 0–2 | L7 reverse proxy hosting the WAF | $0.44/h |
| WAF policy: Microsoft_DefaultRuleSet 2.1 + custom rules | Each custom rule is a tfvars toggle | incl. |
| Log Analytics + diagnostic setting | Access + firewall logs (KQL) | cents |

About **$0.50/hour per team**. Finish with `terraform destroy`.

## DNS

No domain needed. The gateway's public IP gets a free Azure name
(`<prefix>-waf-xxxx.westeurope.cloudapp.azure.com`), an A record Azure manages for you:
`nslookup $(terraform output -raw waf_dns_name)`.

## The app

`app/app.py` is a stdlib-only Python server. Its home page is an attack console: one-click
attacks, a verdict for each (💥 exploited / 🛡 blocked by the WAF), a sandboxed preview of the
response, a flood button, and the KQL to find each request in the logs.
`/search?q=` has a reflected XSS, `/user?id=` a SQLi (in-memory SQLite, fake users) and
`/file?name=` a path traversal. There's no command execution and no real data.
Run it locally with `PORT=8080 python3 app/app.py`.
