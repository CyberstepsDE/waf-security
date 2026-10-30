# =============================================================================
# Cyber Security Demo Web: the WAF lab, in one Terraform
#
#   user ──▶ DNS (Azure name) ──▶ WAF (App Gateway WAF_v2) ──▶ app (Container Instance)
#
# `terraform apply` builds EVERYTHING up front (~10 min, mostly the gateway).
# After that, every phase is a one-line change in terraform.tfvars plus a quick
# re-apply (~1 min). Nothing slow gets rebuilt.
#
#   Phase 1 · the app ......... waf_enabled = false       attacks work everywhere
#   Phase 2 · WAF watches ..... waf_enabled = true        attacks work, but are logged
#   Phase 3 · WAF blocks ...... waf_mode = "Prevention"   attacks get 403
#   Phase 4 · custom rules .... blocked_ips, allowed_ips, blocked_countries, rate_limit_per_min
#
# DNS: the gateway's public IP gets a free Azure name (an A record Azure manages):
#   <prefix>-waf-xxxx.<region>.cloudapp.azure.com
#
# Kept deliberately simple: the app keeps its own public address the whole time,
# so you can compare "direct" (never protected) with "through the WAF".
# =============================================================================

terraform {
  required_version = ">= 1.5"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.5"
    }
  }
}

provider "azurerm" {
  features {}
  # Subscription: export ARM_SUBSCRIPTION_ID=$(az account show --query id -o tsv)
}

# ---------------------------------------------------------------------------
# Variables: set them in terraform.tfvars (copy terraform.tfvars.example)
# ---------------------------------------------------------------------------
variable "prefix" {
  type        = string
  description = "Your team name. Every resource is named after it, so it must be unique in the class."
  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,10}$", var.prefix))
    error_message = "prefix must be 2-11 chars, lowercase letters/digits, starting with a letter."
  }
}

variable "location" {
  type    = string
  default = "westeurope"
}

# ---- Phases 2–4: the WAF ----
variable "waf_enabled" {
  type        = bool
  description = "Phase 1 = false (the gateway is a plain proxy). Phase 2+ = true."
  default     = false
}

variable "waf_mode" {
  type        = string
  description = "Detection = log only (phase 2). Prevention = log and block with 403 (phase 3)."
  default     = "Detection"
  validation {
    condition     = contains(["Detection", "Prevention"], var.waf_mode)
    error_message = "waf_mode must be Detection or Prevention."
  }
}

variable "blocked_ips" {
  type        = list(string)
  description = "Custom rule: client IPs/CIDRs to block, e.g. [\"203.0.113.7/32\"]. Find yours: curl ifconfig.me"
  default     = []
}

variable "allowed_ips" {
  type        = list(string)
  description = "Custom rule (whitelist): these IPs skip EVERY other WAF rule, managed rules included."
  default     = []
}

variable "blocked_countries" {
  type        = list(string)
  description = "Custom rule: block by country code, e.g. [\"DE\"]."
  default     = []
}

variable "rate_limit_per_min" {
  type        = number
  description = "Custom rule: requests per minute per client IP before 403. 0 = no rate limit."
  default     = 60
}

variable "block_scanners" {
  type        = bool
  description = "Custom rule: block known attack tools by User-Agent (sqlmap, nikto, ...)."
  default     = true
}

locals {
  name = var.prefix
  # The app's public name, built from known values so the gateway never waits on it.
  app_fqdn = "${var.prefix}-app-${random_string.dns.result}.${var.location}.azurecontainer.io"
  tags = {
    lab  = "waf-lab"
    team = var.prefix
  }
}

resource "azurerm_resource_group" "main" {
  name     = "${local.name}-waflab-rg"
  location = var.location
  tags     = local.tags
  lifecycle {
    ignore_changes = [tags["created-on"]] # stamped by an Azure Policy
  }
}

resource "random_string" "dns" {
  length  = 4
  special = false
  upper   = false
}

# ===========================================================================
# THE APP: "Cyber Security Demo Web". A small public container with a free
# DNS name: <prefix>-app-xxxx.<region>.azurecontainer.io
# ===========================================================================
resource "azurerm_container_group" "app" {
  name                = "${local.name}-app"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  os_type             = "Linux"
  ip_address_type     = "Public"
  dns_name_label      = "${var.prefix}-app-${random_string.dns.result}"

  container {
    name     = "demoweb"
    image    = "mcr.microsoft.com/azurelinux/base/python:3.12"
    cpu      = "0.5"
    memory   = "0.5"
    commands = ["python3", "-u", "/app/app.py"]
    environment_variables = {
      TEAM = var.prefix
    }
    ports {
      port     = 80
      protocol = "TCP"
    }

    # The app's code and the lab guide (site/index.html, served at /guide),
    # mounted as files.
    volume {
      name       = "app"
      mount_path = "/app"
      read_only  = true
      secret = {
        "app.py"     = base64encode(file("${path.module}/app/app.py"))
        "guide.html" = base64encode(file("${path.module}/../../site/index.html"))
      }
    }
  }

  tags = local.tags
  lifecycle {
    ignore_changes = [tags["created-on"]] # stamped by an Azure Policy
  }
}

# ===========================================================================
# THE WAF: Application Gateway WAF_v2 (an L7 reverse proxy) + WAF policy
# ===========================================================================

# The gateway must live in a subnet. Nothing else uses this network.
resource "azurerm_virtual_network" "main" {
  name                = "${local.name}-vnet"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  address_space       = ["10.10.0.0/16"]
  tags                = local.tags
  lifecycle {
    ignore_changes = [tags["created-on"]] # stamped by an Azure Policy
  }
}

resource "azurerm_subnet" "appgw" {
  name                 = "appgw-subnet"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.10.1.0/24"]
}

# The gateway's public IP, with a free Azure name:
#   <prefix>-waf-xxxx.<region>.cloudapp.azure.com
resource "azurerm_public_ip" "gw" {
  name                = "${local.name}-gw-pip"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  allocation_method   = "Static"
  sku                 = "Standard"
  domain_name_label   = "${var.prefix}-waf-${random_string.dns.result}"
  tags                = local.tags
  lifecycle {
    ignore_changes = [tags["created-on"]] # stamped by an Azure Policy
  }
}

# WAF policy
#   managed rules : Microsoft Default Rule Set 2.1 (OWASP CRS-based: SQLi, XSS,
#                   LFI, RCE, ...). Anomaly scoring: matched rules add points and
#                   rule 949110 blocks once the total crosses the threshold.
#   custom rules  : evaluated FIRST, lowest priority number first.
#   a block is a 403 whose page says Microsoft-Azure-Application-Gateway/v2,
#   which is how you tell "the WAF said no" from "the app said no".
resource "azurerm_web_application_firewall_policy" "waf" {
  name                = "${local.name}-waf-policy"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location

  policy_settings {
    enabled                     = var.waf_enabled
    mode                        = var.waf_mode
    request_body_check          = true
    max_request_body_size_in_kb = 128
  }

  managed_rules {
    managed_rule_set {
      type    = "Microsoft_DefaultRuleSet"
      version = "2.1"
    }
  }

  # Whitelist: priority 1 (the lowest Azure allows), so it runs first. "Allow" ends rule processing,
  # which means attacks from these IPs are NOT inspected either.
  dynamic "custom_rules" {
    for_each = length(var.allowed_ips) > 0 ? [1] : []
    content {
      name      = "AllowListedIps"
      priority  = 1
      rule_type = "MatchRule"
      action    = "Allow"
      match_conditions {
        match_variables {
          variable_name = "RemoteAddr"
        }
        operator           = "IPMatch"
        negation_condition = false
        match_values       = var.allowed_ips
      }
    }
  }

  dynamic "custom_rules" {
    for_each = length(var.blocked_ips) > 0 ? [1] : []
    content {
      name      = "BlockListedIps"
      priority  = 2
      rule_type = "MatchRule"
      action    = "Block"
      match_conditions {
        match_variables {
          variable_name = "RemoteAddr"
        }
        operator           = "IPMatch"
        negation_condition = false
        match_values       = var.blocked_ips
      }
    }
  }

  dynamic "custom_rules" {
    for_each = length(var.blocked_countries) > 0 ? [1] : []
    content {
      name      = "BlockCountries"
      priority  = 3
      rule_type = "MatchRule"
      action    = "Block"
      match_conditions {
        match_variables {
          variable_name = "RemoteAddr"
        }
        operator           = "GeoMatch"
        negation_condition = false
        match_values       = var.blocked_countries
      }
    }
  }

  dynamic "custom_rules" {
    for_each = var.block_scanners ? [1] : []
    content {
      name      = "BlockScanners"
      priority  = 10
      rule_type = "MatchRule"
      action    = "Block"
      match_conditions {
        match_variables {
          variable_name = "RequestHeaders"
          selector      = "User-Agent"
        }
        operator           = "Contains"
        negation_condition = false
        transforms         = ["Lowercase"]
        match_values       = ["sqlmap", "nikto", "nmap", "dirbuster", "masscan"]
      }
    }
  }

  dynamic "custom_rules" {
    for_each = var.rate_limit_per_min > 0 ? [1] : []
    content {
      name                 = "RateLimitPerIp"
      priority             = 20
      rule_type            = "RateLimitRule"
      action               = "Block"
      rate_limit_duration  = "OneMin"
      rate_limit_threshold = var.rate_limit_per_min
      group_rate_limit_by  = "ClientAddr"
      match_conditions {
        match_variables {
          variable_name = "RemoteAddr"
        }
        operator           = "IPMatch"
        negation_condition = false
        match_values       = ["0.0.0.0/0"]
      }
    }
  }

  tags = local.tags
  lifecycle {
    ignore_changes = [tags["created-on"]] # stamped by an Azure Policy
  }
}

# The gateway: public IP :80 → listener → rule → backend pool (the app's name).
# Autoscale min 0 = you pay only the fixed hourly price while idle.
locals {
  fe_ip_name    = "public-frontend"
  fe_port_name  = "port80"
  be_pool_name  = "app-pool"
  be_http_name  = "app-http"
  probe_name    = "app-health"
  listener_name = "http-listener"
  routing_name  = "route-to-app"
}

resource "azurerm_application_gateway" "gw" {
  name                = "${local.name}-appgw"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  firewall_policy_id  = azurerm_web_application_firewall_policy.waf.id

  sku {
    name = "WAF_v2"
    tier = "WAF_v2"
  }

  autoscale_configuration {
    min_capacity = 0
    max_capacity = 2
  }

  gateway_ip_configuration {
    name      = "gw-ipcfg"
    subnet_id = azurerm_subnet.appgw.id
  }

  frontend_port {
    name = local.fe_port_name
    port = 80
  }

  frontend_ip_configuration {
    name                 = local.fe_ip_name
    public_ip_address_id = azurerm_public_ip.gw.id
  }

  backend_address_pool {
    name  = local.be_pool_name
    fqdns = [local.app_fqdn]
  }

  probe {
    name                = local.probe_name
    protocol            = "Http"
    host                = local.app_fqdn
    path                = "/healthz"
    interval            = 15
    timeout             = 10
    unhealthy_threshold = 3
  }

  backend_http_settings {
    name                  = local.be_http_name
    cookie_based_affinity = "Disabled"
    port                  = 80
    protocol              = "Http"
    request_timeout       = 30
    probe_name            = local.probe_name
    host_name             = local.app_fqdn
  }

  http_listener {
    name                           = local.listener_name
    frontend_ip_configuration_name = local.fe_ip_name
    frontend_port_name             = local.fe_port_name
    protocol                       = "Http"
  }

  request_routing_rule {
    name                       = local.routing_name
    rule_type                  = "Basic"
    priority                   = 100
    http_listener_name         = local.listener_name
    backend_address_pool_name  = local.be_pool_name
    backend_http_settings_name = local.be_http_name
  }

  tags = local.tags
  lifecycle {
    ignore_changes = [tags["created-on"]] # stamped by an Azure Policy
  }
}

# Logs: every request (access log) and every WAF decision (firewall log).
# Join them on transactionId_g to follow one request end to end.
resource "azurerm_log_analytics_workspace" "lab" {
  name                = "${local.name}-logs"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = local.tags
  lifecycle {
    ignore_changes = [tags["created-on"]] # stamped by an Azure Policy
  }
}

resource "azurerm_monitor_diagnostic_setting" "gw" {
  name                       = "waf-diagnostics"
  target_resource_id         = azurerm_application_gateway.gw.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.lab.id

  enabled_log {
    category = "ApplicationGatewayFirewallLog"
  }
  enabled_log {
    category = "ApplicationGatewayAccessLog"
  }
}

# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------
output "phase" {
  value = (!var.waf_enabled ? "1 · the app (WAF off)" :
    var.waf_mode == "Detection" ? "2 · WAF watches (Detection)" :
    length(concat(var.blocked_ips, var.allowed_ips, var.blocked_countries)) > 0 ? "4 · custom rules" :
  "3 · WAF blocks (Prevention)")
}

output "app_url" {
  description = "The app, directly. No WAF on this path, ever."
  value       = "http://${azurerm_container_group.app.fqdn}"
}

output "waf_url" {
  description = "The app through the gateway / WAF."
  value       = "http://${azurerm_public_ip.gw.fqdn}"
}

output "waf_dns_name" {
  description = "The A record Azure created for the gateway's public IP."
  value       = azurerm_public_ip.gw.fqdn
}

output "gateway_ip" {
  value = azurerm_public_ip.gw.ip_address
}

output "resource_group" {
  value = azurerm_resource_group.main.name
}

output "container_name" {
  value = azurerm_container_group.app.name
}

output "log_workspace_id" {
  description = "Log Analytics workspace GUID, used by ./lab.sh logs."
  value       = azurerm_log_analytics_workspace.lab.workspace_id
}

output "logs_portal_url" {
  description = "Open this and paste a KQL query."
  value       = "https://portal.azure.com/#resource${azurerm_log_analytics_workspace.lab.id}/logs"
}
