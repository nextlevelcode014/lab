resource "proxmox_virtual_environment_vm" "tails" {
  name      = "lab-tails"
  vm_id     = 904
  node_name = var.node_name
  pool_id   = "lab"
  tags      = ["lab", "tails"]

  started         = true
  on_boot         = false
  stop_on_destroy = true

  bios       = "seabios"
  boot_order = ["ide2"]

  cdrom {
    interface = "ide2"
    file_id   = "local:iso/${var.tails_iso}"
  }

  cpu {
    cores = 2
    type  = "x86-64-v2-AES"
  }

  memory {
    dedicated = 4096
  }

  operating_system {
    type = "l26"
  }

  network_device {
    bridge = "vmbr2"
    model  = "virtio"
  }

  vga {
    type = "std"
  }
}
