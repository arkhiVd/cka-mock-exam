locals {
  prefix = "lab-${var.run_id}"
  tags = {
    managed_by = "terraform"
    owner      = var.owner
    run_id     = var.run_id
    expires_at = var.expires_at
  }
  subnet_cidr = "10.42.0.0/24"
  host_ip     = cidrhost(local.subnet_cidr, 4)
  target_ips  = { for i in range(var.target_count) : "node${i + 1}" => cidrhost(local.subnet_cidr, 5 + i) }
  private_ips = merge({ host = local.host_ip }, local.target_ips)
  admin_user  = "labadmin"
}

resource "azurerm_virtual_network" "lab" {
  name                = "${local.prefix}-net"
  resource_group_name = var.resource_group_name
  location            = var.location
  address_space       = [local.subnet_cidr]
  tags                = local.tags

  lifecycle {
    precondition {
      condition     = timecmp(var.expires_at, plantimestamp()) > 0
      error_message = "The approved run has expired."
    }
  }
}

resource "azurerm_subnet" "lab" {
  name                            = "${local.prefix}-subnet"
  resource_group_name             = var.resource_group_name
  virtual_network_name            = azurerm_virtual_network.lab.name
  address_prefixes                = [local.subnet_cidr]
  default_outbound_access_enabled = false
}

resource "azurerm_network_security_group" "lab" {
  name                = "${local.prefix}-filter"
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = local.tags

  security_rule {
    name                       = "tunnel"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_address_prefixes    = distinct([var.admin_cidr, var.candidate_cidr])
    source_port_range          = "*"
    destination_address_prefix = local.host_ip
    destination_port_range     = "22"
  }

  dynamic "security_rule" {
    for_each = var.target_count > 0 ? [1] : []
    content {
      name                         = "private"
      priority                     = 110
      direction                    = "Inbound"
      access                       = "Allow"
      protocol                     = "Tcp"
      source_address_prefix        = local.host_ip
      source_port_range            = "*"
      destination_address_prefixes = values(local.target_ips)
      destination_port_range       = "22"
    }
  }

  # Override the built-in VNet and load balancer allow rules.
  security_rule {
    name                       = "deny-other"
    priority                   = 4000
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_address_prefix      = "*"
    source_port_range          = "*"
    destination_address_prefix = "*"
    destination_port_range     = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "lab" {
  subnet_id                 = azurerm_subnet.lab.id
  network_security_group_id = azurerm_network_security_group.lab.id
}

resource "azurerm_public_ip" "host" {
  name                = "${local.prefix}-ip"
  resource_group_name = var.resource_group_name
  location            = var.location
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = local.tags
}

resource "azurerm_network_interface" "lab" {
  for_each                       = local.private_ips
  name                           = "${local.prefix}-${each.key}-nic"
  resource_group_name            = var.resource_group_name
  location                       = var.location
  accelerated_networking_enabled = var.accelerated_networking
  tags                           = local.tags

  ip_configuration {
    name                          = "primary"
    subnet_id                     = azurerm_subnet.lab.id
    private_ip_address_allocation = "Static"
    private_ip_address            = each.value
    public_ip_address_id          = each.key == "host" ? azurerm_public_ip.host.id : null
  }

  # Keep the filter attached throughout every interface's lifetime.
  depends_on = [azurerm_subnet_network_security_group_association.lab]
}

resource "azurerm_linux_virtual_machine" "lab" {
  for_each                        = local.private_ips
  name                            = "${local.prefix}-${each.key}"
  resource_group_name             = var.resource_group_name
  location                        = var.location
  size                            = each.key == "host" ? var.vm_size : var.target_vm_size
  priority                        = "Regular"
  network_interface_ids           = [azurerm_network_interface.lab[each.key].id]
  admin_username                  = local.admin_user
  disable_password_authentication = true
  tags                            = local.tags

  admin_ssh_key {
    username   = local.admin_user
    public_key = var.admin_ssh_public_key
  }

  custom_data = each.key == "host" ? base64encode(templatefile("${path.module}/host-cloud-init.yaml.tftpl", {
    candidate_ssh_public_key = var.candidate_ssh_public_key
  })) : null

  os_disk {
    name                 = "${local.prefix}-${each.key}-os"
    caching              = "ReadWrite"
    storage_account_type = "StandardSSD_LRS"
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = var.image_version
  }
}

output "host_public_ip" {
  description = "Operator connection endpoint."
  value       = azurerm_public_ip.host.ip_address
  sensitive   = true
}

output "private_ips" {
  description = "Address inventory for private provisioning."
  value       = local.private_ips
  sensitive   = true
}
