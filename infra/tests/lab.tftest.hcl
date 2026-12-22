mock_provider "azurerm" {}

variables {
  subscription_id      = "00000000-0000-0000-0000-000000000001"
  resource_group_name  = "demo-group"
  location             = "westus"
  run_id               = "abcd1234"
  owner                = "demo"
  expires_at           = "2099-01-01T00:00:00Z"
  admin_cidr           = "1.1.1.1/32"
  candidate_cidr       = "8.8.8.8/32"
  admin_ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI${join("", [for i in range(43) : "A"])}"
  image_version        = "24.04.202601010"
  vm_size              = "Standard_D2ds_v5"
}

run "single_host" {
  command = plan

  assert {
    condition = (
      length(azurerm_linux_virtual_machine.lab) == 1 &&
      length(azurerm_network_interface.lab) == 1 &&
      azurerm_network_interface.lab["host"].accelerated_networking_enabled &&
      !azurerm_subnet.lab.default_outbound_access_enabled &&
      azurerm_public_ip.host.sku == "Standard" &&
      azurerm_public_ip.host.allocation_method == "Static"
    )
    error_message = "Expected one host on a private subnet with one explicit address."
  }

  assert {
    condition = (
      azurerm_linux_virtual_machine.lab["host"].disable_password_authentication &&
      azurerm_linux_virtual_machine.lab["host"].admin_password == null &&
      one(azurerm_linux_virtual_machine.lab["host"].admin_ssh_key).public_key == var.admin_ssh_public_key &&
      azurerm_linux_virtual_machine.lab["host"].priority == "Regular" &&
      one(azurerm_linux_virtual_machine.lab["host"].source_image_reference).version == var.image_version &&
      one(azurerm_linux_virtual_machine.lab["host"].os_disk).storage_account_type == "StandardSSD_LRS" &&
      strcontains(base64decode(azurerm_linux_virtual_machine.lab["host"].custom_data), "qemu-system-x86") &&
      !strcontains(base64decode(azurerm_linux_virtual_machine.lab["host"].custom_data), "candidate_authorized_keys")
    )
    error_message = "Expected key-only access, pinned image, standard storage and host bootstrap without a candidate key."
  }

  assert {
    condition = (
      length(azurerm_network_security_group.lab.security_rule) == 2 &&
      alltrue([for rule in azurerm_network_security_group.lab.security_rule :
        rule.direction == "Inbound" && (rule.access == "Allow" ? (
          rule.priority == 100 && rule.protocol == "Tcp" && rule.destination_port_range == "22" &&
          rule.destination_address_prefix == "10.42.0.4" &&
          toset(rule.source_address_prefixes) == toset([var.admin_cidr, var.candidate_cidr])
          ) : (
          rule.access == "Deny" && rule.priority == 4000 && rule.protocol == "*" &&
          rule.source_address_prefix == "*" && rule.destination_address_prefix == "*" &&
          rule.destination_port_range == "*"
        ))
      ])
    )
    error_message = "Allow SSH only from both known addresses, then deny every other inbound connection."
  }

  assert {
    condition = alltrue([for tags in [
      azurerm_linux_virtual_machine.lab["host"].tags,
      azurerm_virtual_network.lab.tags,
      azurerm_network_interface.lab["host"].tags,
      azurerm_public_ip.host.tags,
      azurerm_network_security_group.lab.tags
    ] : tags.run_id == var.run_id && tags.owner == var.owner && tags.expires_at == var.expires_at])
    error_message = "Expected ownership and expiry tags."
  }
}

run "candidate_tunnel" {
  command = plan
  variables {
    candidate_ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI${join("", [for i in range(43) : "B"])}"
  }
  assert {
    condition = (
      strcontains(base64decode(azurerm_linux_virtual_machine.lab["host"].custom_data), "command=\"/bin/false\",restrict,port-forwarding,permitopen=\"127.0.0.1:8765\",permitlisten=\"localhost:1\"") &&
      strcontains(base64decode(azurerm_linux_virtual_machine.lab["host"].custom_data), "/etc/practice/candidate_authorized_keys")
    )
    error_message = "Expected a restricted candidate tunnel account when a candidate key is supplied."
  }
}

run "private_fallback" {
  command = plan
  variables {
    target_count           = 2
    target_vm_size         = "Standard_D2s_v5"
    accelerated_networking = true
    candidate_cidr         = "1.1.1.1/32"
  }
  assert {
    condition = (
      length(azurerm_linux_virtual_machine.lab) == 3 &&
      length(azurerm_network_interface.lab) == 3 &&
      azurerm_network_interface.lab["host"].accelerated_networking_enabled &&
      alltrue([for name, nic in azurerm_network_interface.lab : (
        name == "host" || (
          one(nic.ip_configuration).public_ip_address_id == null &&
          azurerm_linux_virtual_machine.lab[name].size == var.target_vm_size &&
          azurerm_linux_virtual_machine.lab[name].disable_password_authentication &&
          azurerm_linux_virtual_machine.lab[name].custom_data == null
        )
      )])
    )
    error_message = "Targets must have private addresses and use their own size."
  }
  assert {
    condition = (
      length(azurerm_network_security_group.lab.security_rule) == 3 &&
      length([for rule in azurerm_network_security_group.lab.security_rule : rule if(
        rule.priority == 110 && rule.access == "Allow" && rule.direction == "Inbound" &&
        rule.protocol == "Tcp" && rule.destination_port_range == "22" &&
        rule.source_address_prefix == "10.42.0.4" &&
        toset(rule.destination_address_prefixes) == toset(["10.42.0.5", "10.42.0.6"])
      )]) == 1
    )
    error_message = "Only the host should initiate target sessions."
  }
}

run "reject_broad_access" {
  command = plan
  variables {
    admin_cidr     = "0.0.0.0/0"
    candidate_cidr = "10.0.0.1/32"
  }
  expect_failures = [var.admin_cidr, var.candidate_cidr]
}

run "reject_malformed_sources" {
  command = plan
  variables {
    admin_cidr     = "1.2.3.4/24"
    candidate_cidr = "::1/128"
  }
  expect_failures = [var.admin_cidr, var.candidate_cidr]
}

run "reject_ambiguous_inputs" {
  command = plan
  variables {
    admin_ssh_public_key = "invalid"
    image_version        = "latest"
    run_id               = "../other"
    resource_group_name  = "demo/other"
  }
  expect_failures = [var.admin_ssh_public_key, var.image_version, var.run_id, var.resource_group_name]
}

run "reject_malformed_candidate_key" {
  command = plan
  variables {
    candidate_ssh_public_key = "not-a-key"
  }
  expect_failures = [var.candidate_ssh_public_key]
}

run "reject_oversized_fallback" {
  command = plan
  variables {
    target_count   = 7
    target_vm_size = "Standard_D2s_v5"
  }
  expect_failures = [var.target_count]
}

run "reject_unsized_targets" {
  command = plan
  variables {
    target_count = 1
  }
  expect_failures = [var.target_vm_size]
}

run "reject_expired_allocation" {
  command = plan
  variables {
    expires_at = "2025-12-01T00:00:00Z"
  }
  expect_failures = [azurerm_virtual_network.lab]
}
