variable "subscription_id" {
  type        = string
  nullable    = false
  description = "Authorized subscription containing the existing lab group."
  sensitive   = true
  validation {
    condition     = can(regex("(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", var.subscription_id))
    error_message = "Use the authorized subscription UUID."
  }
}

variable "resource_group_name" {
  type        = string
  nullable    = false
  description = "Existing group covered by the operator's scoped Contributor assignment."
  validation {
    condition     = can(regex("^[a-zA-Z0-9_.()-]{1,90}$", var.resource_group_name)) && !endswith(var.resource_group_name, ".")
    error_message = "Provide an existing group name without a path or trailing period."
  }
}

variable "location" {
  type        = string
  nullable    = false
  description = "Azure region code with verified quota and pricing."
  validation {
    condition     = can(regex("^[a-z0-9]+$", var.location))
    error_message = "Use the short region code."
  }
}

variable "run_id" {
  type        = string
  nullable    = false
  description = "Unique, opaque allocation identifier."
  validation {
    condition     = can(regex("^[a-z0-9]{8,16}$", var.run_id))
    error_message = "Use 8 to 16 lowercase alphanumeric characters."
  }
}

variable "owner" {
  type        = string
  nullable    = false
  description = "Opaque owner tag for cleanup."
  validation {
    condition     = can(regex("^[a-zA-Z0-9_-]{1,48}$", var.owner))
    error_message = "Provide a short, opaque owner identifier."
  }
}

variable "expires_at" {
  type        = string
  nullable    = false
  description = "Absolute UTC cleanup deadline enforced by the external scheduler."
  validation {
    condition     = can(formatdate("YYYY", var.expires_at)) && endswith(var.expires_at, "Z")
    error_message = "Use an RFC 3339 UTC timestamp ending in Z."
  }
}

locals {
  # Require canonical unicast IPv4 hosts. Exclude private and special-use ranges.
  reserved = [
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
    "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24",
    "192.88.99.0/24", "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24",
    "203.0.113.0/24", "224.0.0.0/3"
  ]
}

variable "admin_cidr" {
  type        = string
  nullable    = false
  description = "Public IPv4 source for operator SSH."
  sensitive   = true
  validation {
    condition = try(
      var.admin_cidr == "${cidrhost(var.admin_cidr, 0)}/32" && can(cidrnetmask(var.admin_cidr)) &&
      alltrue([for block in local.reserved :
        cidrhost(replace(var.admin_cidr, "/32", "/${split("/", block)[1]}"), 0) != cidrhost(block, 0)
      ]), false
    )
    error_message = "Use a public IPv4 address with a /32 prefix."
  }
}

variable "candidate_cidr" {
  type        = string
  nullable    = false
  description = "Public IPv4 source for the learner's restricted SSH tunnel."
  sensitive   = true
  validation {
    condition = try(
      var.candidate_cidr == "${cidrhost(var.candidate_cidr, 0)}/32" && can(cidrnetmask(var.candidate_cidr)) &&
      alltrue([for block in local.reserved :
        cidrhost(replace(var.candidate_cidr, "/32", "/${split("/", block)[1]}"), 0) != cidrhost(block, 0)
      ]), false
    )
    error_message = "Use a public IPv4 address with a /32 prefix."
  }
}

variable "admin_ssh_public_key" {
  type        = string
  nullable    = false
  sensitive   = true
  description = "Single OpenSSH public key of the setup operator."
  validation {
    condition     = can(regex("^ssh-(ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}|rsa AAAAB3NzaC1yc2E[A-Za-z0-9+/]{350,}={0,2})( [^\\r\\n]+)?$", var.admin_ssh_public_key))
    error_message = "Supply one trimmed Ed25519 or RSA OpenSSH public key."
  }
}

variable "candidate_ssh_public_key" {
  type        = string
  default     = ""
  nullable    = false
  sensitive   = true
  description = "Optional OpenSSH public key for the restricted candidate tunnel account."
  validation {
    condition = (
      var.candidate_ssh_public_key == "" ||
      can(regex("^ssh-(ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}|rsa AAAAB3NzaC1yc2E[A-Za-z0-9+/]{350,}={0,2})( [^\\r\\n]+)?$", var.candidate_ssh_public_key))
    )
    error_message = "Supply one trimmed Ed25519 or RSA OpenSSH public key, or leave empty."
  }
}

variable "image_version" {
  type        = string
  nullable    = false
  description = "Exact regional Canonical Ubuntu Server 24.04 LTS Gen2 AMD64 build."
  validation {
    condition     = can(regex("^[0-9]+[.][0-9]+[.][0-9]+$", var.image_version))
    error_message = "Pin a numeric image version."
  }
}

variable "vm_size" {
  type        = string
  nullable    = false
  description = "Approved host SKU with enough scratch storage."
  validation {
    condition     = can(regex("^Standard_[A-Za-z0-9_-]+$", var.vm_size))
    error_message = "Select a verified Standard VM size."
  }
}

variable "accelerated_networking" {
  type        = bool
  nullable    = false
  description = "Enable acceleration on compatible host and target SKUs."
  default     = true
}

variable "target_count" {
  type        = number
  nullable    = false
  description = "Optional number of private VMs if local guests are unavailable."
  default     = 0
  validation {
    condition     = var.target_count >= 0 && var.target_count <= 6 && floor(var.target_count) == var.target_count
    error_message = "Use a whole number of private targets between zero and six."
  }
}

variable "target_vm_size" {
  type        = string
  nullable    = false
  description = "Verified private VM SKU when requesting extra capacity."
  default     = ""
  validation {
    condition     = var.target_count == 0 || can(regex("^Standard_[A-Za-z0-9_-]+$", var.target_vm_size))
    error_message = "Select a Standard VM size for private targets."
  }
}
