---
title: Proxmox 导入 VM 虚拟机笔记
date: 2026-10-13 02:00
desc: qemu-img 格式转换与 qm importdisk 导入虚拟机的操作记录。
summary: 用 qemu-img 把 vmdk 转成 qcow2，再用 qm importdisk 导入 Proxmox 的操作记录。
why: VMware 迁移到 Proxmox 就这两步，命令直接抄，附启动不了时的排查思路。
---
## Proxmox 导入 VM 虚拟机

Proxmox 上面创建空的虚拟机

**转换 vmdk 文件**

```
qemu-img convert -f vmdk -O qcow2 vmdk文件名称 转换成qcow2的名称

qemu-img convert -f vmdk -O qcow2 myvm-disk1.vmdk myvm-disk1.qcow2
```

**导入**

**例如：**

```
qm importovf <vm id> <**.ovf>  <storage pool> --format <disk-fs>
vmid 就是虚拟的ID
ovf 就是ovf文件
storage pool 就是PVE面板里vm储存池的名称（例local-lvm）。你想把虚拟机储存在那个位置,就填哪个
<disk-fs>就是虚拟机的磁盘格式，有raw/qcow2/vmdk
```

```
qm importdisk 137 kali-2023.1-vmware-amd64-disk1.vmdk local-zfs --format qcow2
//转换成qcow2格式后导入平台
qm importdisk 虚拟机编号 qcow2文件路径 --format qcow2 local-zfs
```

导入后在 web 页面查看到已经导入的虚拟机，
硬件-双击未使用的硬盘-更换为 IDE

选项-引导顺序-勾选 IDE 硬盘，取消勾选网络设备 net0


若无法正常启动，多尝试更换虚拟设备类型再重新启动

控制器：VirtIO SCSI single

**参考**

https://zhuanlan.zhihu.com/p/630905099

https://blog.csdn.net/qq_21127151/article/details/108317894

https://kiritow.com/migrate-vm-from-vmware-to-proxmox/
