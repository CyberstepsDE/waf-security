# WAF Security: Cyber Security Demo Web

A 1-hour, hands-on WAF lab. Students deploy a deliberately vulnerable app, break into it, then add
one layer at a time and watch the same attack go from **works** to **logged** to **blocked**.

| Path | What it is |
|------|------------|
| [`site/index.html`](./site/index.html) | The student guide: steps, expected results, log investigation playbook + log decoder, resources, instructor setup. Open it directly. The deployed app also serves it at `/guide`. |
| [`lab/terraform/`](./lab/terraform/) | The lab: one Terraform that deploys everything, `terraform.tfvars` toggles for each phase, the app, and the `lab.sh` toolbox. See its [README](./lab/terraform/README.md). |

## The four phases

Deploy everything once (`terraform apply`, ~10–15 min), then flip one toggle in `terraform.tfvars` per phase:

| # | Toggle | Azure | AWS equivalent |
|---|--------|-------|----------------|
| 1 | `waf_enabled = false`: the app alone, attacks work | Container Instances behind App Gateway | ECS/Fargate behind ALB |
| 2 | `waf_enabled = true`: Detection, attacks logged | WAF_v2 policy + Log Analytics | AWS WAF (`count`) + CloudWatch |
| 3 | `waf_mode = "Prevention"`: attacks get 403 | WAF policy, Prevention | AWS WAF (`block`) |
| 4 | IP block, whitelist, geo, rate limit | WAF policy custom rules | AWS WAF rules + rate-based rules |

## Quick start

```bash
cd lab/terraform
cp terraform.tfvars.example terraform.tfvars    # set your prefix
export ARM_SUBSCRIPTION_ID=$(az account show --query id -o tsv)
terraform init && terraform apply
terraform destroy                                # same day: about $0.50/hour per team
```

A WAF reduces risk. It doesn't replace validation and authorization in your code.
