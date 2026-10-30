#!/usr/bin/env bash
# Lab toolbox: attack, flood and read the logs of YOUR deployment.
# Phases are changed in terraform.tfvars + `terraform apply`, not here.
# Run ./lab.sh with no arguments for help.

set -euo pipefail
cd "$(dirname "$0")"

export AZURE_EXTENSION_USE_DYNAMIC_INSTALL=yes_without_prompt
export AZURE_CORE_ONLY_SHOW_ERRORS=true

if [[ -t 1 ]]; then B=$'\e[1m'; D=$'\e[2m'; R=$'\e[31m'; G=$'\e[32m'; Y=$'\e[33m'; C=$'\e[36m'; N=$'\e[0m'
else B=; D=; R=; G=; Y=; C=; N=; fi
say()  { echo "${C}▶${N} $*"; }
ok()   { echo "${G}✔${N} $*"; }
warn() { echo "${Y}!${N} $*"; }
die()  { echo "${R}✖ $*${N}" >&2; exit 1; }
hr()   { echo "${D}────────────────────────────────────────────────────────────${N}"; }

out() { terraform output -raw "$1" 2>/dev/null || true; }
need_deploy() { [[ -n "$(out waf_url)" ]] || die "Nothing deployed yet. Run: terraform init && terraform apply"; }

urls() {
  need_deploy
  hr
  echo "${B}Phase $(out phase)${N}"
  echo "  App, direct (never protected): ${B}$(out app_url)${N}"
  echo "  App, through the gateway/WAF:  ${B}$(out waf_url)${N}   (gateway IP $(out gateway_ip))"
  echo "  DNS (Azure-managed A record):  $(out waf_dns_name) → $(out gateway_ip)"
  echo "  Lab guide:                     $(out waf_url)/guide"
  echo "  Logs in the portal:            $(out logs_portal_url)"
  hr
}

# --- attack battery (CLI twin of the site's console) ------------------------
probe() { # probe "name" "proof-string-or-empty" curl-args...
  local name=$1 proof=$2; shift 2
  local body code v
  body=$(mktemp)
  code=$(curl -s -o "$body" -w '%{http_code}' --max-time 15 "$@" || echo 000)
  if [[ $code == 403 ]] && grep -qi "Application-Gateway" "$body"; then v="${Y}🛡  BLOCKED by WAF${N}"
  elif [[ -n $proof ]] && grep -qF -- "$proof" "$body"; then v="${R}💥 EXPLOITED${N}"
  elif [[ $code == 200 ]]; then v="${G}✔  reached the app${N}"
  elif [[ $code == 502 ]]; then v="${R}✖  502: gateway can't reach the app${N}"
  else v="${R}? unexpected${N}"; fi
  rm -f "$body"
  printf "  %-22s %s  %s\n" "$name" "$code" "$v"
}

attack() {
  local url=$1
  echo "${B}Attacking $url${N}"
  probe "Normal visit"      ""                                 "$url/user?id=1"
  probe "Normal search"     ""                                 -G "$url/search" --data-urlencode "q=running shoes"
  probe "SQL injection"     "4 row(s)"                         -G "$url/user"   --data-urlencode "id=1' OR '1'='1"
  probe "XSS"               "<script>alert('hacked')</script>" -G "$url/search" --data-urlencode "q=<script>alert('hacked')</script>"
  probe "Path traversal"    "root:"                            -G "$url/file"   --data-urlencode "name=../../etc/passwd"
  probe "Command injection" ""                                 -G "$url/search" --data-urlencode "q=; cat /etc/passwd"
  probe "Scanner (sqlmap)"  ""                                 -A "sqlmap/1.8" "$url/"
}

# --- log queries ------------------------------------------------------------
kql() {
  command -v az >/dev/null || die "Azure CLI (az) not found."
  az monitor log-analytics query -w "$(out log_workspace_id)" --analytics-query "$1" -t "${SINCE:-PT30M}" -o "${OUT:-table}"
}

logs() {
  need_deploy
  case ${1:-waf} in
    waf) say "WAF decisions, last ${SINCE:-PT30M} (newest first; SINCE=PT2H for more). Logs arrive 2–5 min after the request."
      kql 'AzureDiagnostics
| where Category == "ApplicationGatewayFirewallLog"
| project Time=format_datetime(TimeGenerated,"yyyy-MM-dd HH:mm:ss"), ClientIp=clientIp_s, Uri=requestUri_s, Rule=ruleId_s, Action=action_s, Message=substring(Message,0,60), Matched=substring(details_data_s,0,50), TxId=transactionId_g
| order by Time desc | take 40' ;;
    access) say "Every request through the gateway: who, what, status code."
      kql 'AzureDiagnostics
| where Category == "ApplicationGatewayAccessLog"
| project Time=format_datetime(TimeGenerated,"yyyy-MM-dd HH:mm:ss"), ClientIp=clientIP_s, Method=httpMethod_s, Uri=substring(requestUri_s,0,60), Status=httpStatus_d, UserAgent=substring(userAgent_s,0,30), TxId=transactionId_g
| order by Time desc | take 40' ;;
    top) say "Who attacked most, and with which rules?"
      kql 'AzureDiagnostics
| where Category == "ApplicationGatewayFirewallLog"
| summarize Hits=count(), Rules=make_set(ruleId_s, 8) by ClientIp=clientIp_s
| order by Hits desc' ;;
    trace) [[ -n ${2:-} ]] || die "Usage: ./lab.sh logs trace <TxId>   (copy a TxId from ./lab.sh logs)"
      say "Everything the gateway logged for one request, joined on transactionId."
      kql "AzureDiagnostics
| where transactionId_g == \"$2\"
| project Time=format_datetime(TimeGenerated,\"yyyy-MM-dd HH:mm:ss\"), Category, ClientIp=coalesce(clientIp_s, clientIP_s), Uri=requestUri_s, Status=httpStatus_d, Rule=ruleId_s, Action=action_s, Message" ;;
    app) say "The app's own log: what actually reached the container (last 30 lines)."
      az container logs -g "$(out resource_group)" -n "$(out container_name)" | tail -30 ;;
    *) die "logs: waf | access | top | trace <TxId> | app" ;;
  esac
}

# --- commands ---------------------------------------------------------------
cmd=${1:-help}; shift || true
case $cmd in
  check)
    command -v terraform >/dev/null || die "terraform not found. Use Azure Cloud Shell (portal → >_), which has it built in."
    command -v az >/dev/null || die "Azure CLI (az) not found."
    sub=$(az account show --query id -o tsv 2>/dev/null) || die "Not logged in. Run: az login"
    ok "terraform $(terraform version | head -1 | awk '{print $2}')"
    ok "subscription: $(az account show --query name -o tsv) ($sub)"
    for ns in Microsoft.ContainerInstance Microsoft.Network Microsoft.OperationalInsights Microsoft.Insights; do
      st=$(az provider show -n $ns --query registrationState -o tsv 2>/dev/null || echo "?")
      [[ $st == Registered ]] && ok "$ns registered" || { warn "$ns is $st → registering"; az provider register -n $ns >/dev/null; }
    done
    [[ -f terraform.tfvars ]] && ok "terraform.tfvars exists" || warn "No terraform.tfvars yet: cp terraform.tfvars.example terraform.tfvars, then set your prefix"
    echo "  Before terraform: ${B}export ARM_SUBSCRIPTION_ID=$sub${N}"
    ok "your public IP: $(curl -s --max-time 5 https://api.ipify.org || echo '?')" ;;

  urls|status) urls ;;

  myip) curl -s --max-time 5 https://api.ipify.org; echo ;;

  attack)
    if [[ -n ${1:-} ]]; then attack "$1"; exit; fi
    need_deploy
    attack "$(out app_url)"; echo "  ${D}↑ direct to the app: no WAF on this path${N}"; echo
    attack "$(out waf_url)"; echo "  ${D}↑ through the gateway · phase $(out phase)${N}" ;;

  flood)
    need_deploy; url=$(out waf_url); n=${1:-150}
    say "Sending $n requests to $url/api/ping …"
    seq 1 "$n" | xargs -P 10 -I{} curl -s -o /dev/null -w '%{http_code}\n' --max-time 10 "$url/api/ping?flood={}" \
      | sort | uniq -c | awk '{printf "  %5d × HTTP %s%s\n", $1, $2, ($2=="403" ? "   ← rate limited by the WAF" : "")}' ;;

  logs) logs "$@" ;;

  *)
    cat <<EOF
${B}Lab toolbox${N}. Change phases in ${B}terraform.tfvars${N} + ${B}terraform apply${N}; use this to test them.

  ${B}./lab.sh check${N}          tools, login, providers, your IP
  ${B}./lab.sh urls${N}           your URLs and current phase
  ${B}./lab.sh attack [url]${N}   fire 7 requests at the app, direct and through the WAF
  ${B}./lab.sh flood [n]${N}      burst n requests (default 150) through the WAF
  ${B}./lab.sh myip${N}           your public IP (for blocked_ips / allowed_ips)
  ${B}./lab.sh logs [waf|access|top|trace <TxId>|app]${N}
                          OUT=json ./lab.sh logs → paste into the guide's Log decoder
EOF
    ;;
esac
