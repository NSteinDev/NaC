# NaC - Network as Code

A reproducible two-site WAN lab: [Containerlab](https://containerlab.dev/)
builds the topology, Ansible configures OSPF on the FRRouting routers, and a
Python script verifies that the routing actually converged and that both sites
can reach each other.

The point of the repository is the second half. Building a topology is cheap;
proving that a configuration change produced the intended forwarding state is
the part that matters in production, so the verification step has its own
script and returns a non-zero exit code on failure, which makes it usable in
CI.

## Topology

```
   site A                        transit                        site B
                                                   
  pc-a                  r-a                 wan                 r-b                  pc-b
10.1.1.10 ---------- 10.1.1.1          10.255.0.2          10.2.2.1 ---------- 10.2.2.10
                     10.255.0.1 ------ 10.255.0.5 ------ 10.255.0.6
                        eth2              eth1/eth2            eth2
```

| Node | Role           | LAN           | WAN link        | OSPF router id |
|------|----------------|---------------|-----------------|----------------|
| r-a  | site A edge    | 10.1.1.1/24   | 10.255.0.1/30   | 10.255.0.1     |
| wan  | transit        | -             | 10.255.0.2/30, 10.255.0.5/30 | 10.255.0.2 |
| r-b  | site B edge    | 10.2.2.1/24   | 10.255.0.6/30   | 10.255.0.6     |
| pc-a | site A host    | 10.1.1.10/24  | -               | -              |
| pc-b | site B host    | 10.2.2.10/24  | -               | -              |

All routers run OSPF in a single backbone area (0.0.0.0). The lab is small
enough that a multi-area design would add complexity without showing anything
new.

## Requirements

- Docker
- Containerlab
- Ansible with the `community.docker` collection:
  `ansible-galaxy collection install community.docker`

Ansible reaches the routers through the Docker socket, not over SSH. No SSH
daemon is installed in the containers, which keeps the lab reproducible on any
host that can run Containerlab.

## Running the lab

Start the topology:

```
sudo containerlab deploy -t lab/standorte.clab.yml
```

Configure the routers:

```
cd ansible
ansible-playbook configure_ospf.yml
```

Verify the result:

```
python3 verify/verify_connectivity.py
```

Tear the lab down again:

```
sudo containerlab destroy -t lab/standorte.clab.yml
```

## Verification output

On a freshly deployed lab the script waits for OSPF to converge and, if the
routes are not in the forwarding table yet, retries the first ping; both
waits print one line while they poll. Once the lab has settled, a run looks
like this:

```
Verifying the standorte lab

OSPF adjacencies
OK    OSPF on r-a: 1 neighbour(s) Full
OK    OSPF on wan: 2 neighbour(s) Full
OK    OSPF on r-b: 1 neighbour(s) Full

End to end reachability
OK    Ping site A host to site B host (pc-a -> 10.2.2.10)
OK    Ping site B host to site A host (pc-b -> 10.1.1.10)

All checks passed.
```

If the adjacencies are not up within two minutes, the script prints the raw
`show ip ospf neighbor` output of the affected router and exits with code 1,
so a failed run is visible to a CI job and not just to a reader.

## Repository layout

```
lab/standorte.clab.yml        Containerlab topology
lab/daemons                   FRR daemon selection, mounted into the routers
ansible/inventory.yml         Static inventory, Docker connection
ansible/host_vars/            Interfaces, OSPF router id and networks per router
ansible/templates/frr.conf.j2 FRR configuration template
ansible/configure_ospf.yml    Renders and applies the configuration
verify/verify_connectivity.py Waits for OSPF, then checks adjacencies and reachability
```

Containerlab writes its runtime state to `lab/clab-standorte/`. That directory
contains generated TLS material and is excluded from the repository.
