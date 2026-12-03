#!/usr/bin/env python3
"""Verify the state of the two-site Containerlab topology.

The script checks two things, in this order:

1. Every FRR router has reached the OSPF adjacencies it is supposed to
   have (state "Full").
2. Both site hosts can reach each other end to end.

It talks to the lab through "docker exec", so no SSH daemon is needed
inside the containers. The exit code is 0 when all checks pass and 1
when at least one check fails, which makes the script usable in CI.
"""

import subprocess
import sys

# Containerlab prefixes every container with "clab-" and the lab name
# from lab/standorte.clab.yml.
CONTAINER_PREFIX = "clab-standorte-"

# Number of OSPF neighbours each router is expected to have.
# r-a and r-b each face the transit router, wan faces both of them.
EXPECTED_NEIGHBOURS = {
    "r-a": 1,
    "wan": 2,
    "r-b": 1,
}

# End to end reachability between the two site hosts.
PING_CHECKS = [
    {"source": "pc-a", "target": "10.2.2.10", "description": "site A host to site B host"},
    {"source": "pc-b", "target": "10.1.1.10", "description": "site B host to site A host"},
]

PING_COUNT = 3
PING_TIMEOUT_SECONDS = 2


def run_in_container(node, command):
    """Run a command inside a lab container.

    Returns a tuple of the exit code and the combined output.
    """
    container = CONTAINER_PREFIX + node
    full_command = ["docker", "exec", container] + command
    result = subprocess.run(
        full_command,
        capture_output=True,
        text=True,
        check=False,
    )
    output = result.stdout + result.stderr
    return result.returncode, output


def count_full_neighbours(output):
    """Count the OSPF neighbours that are in state Full.

    The state column of "show ip ospf neighbor" contains the word
    "Full" for an established adjacency, so counting those lines is
    enough and does not depend on the exact column layout.
    """
    count = 0
    for line in output.splitlines():
        if "Full" in line:
            count = count + 1
    return count


def check_ospf_neighbours(node, expected_count):
    """Check that one router has all expected OSPF adjacencies."""
    exit_code, output = run_in_container(node, ["vtysh", "-c", "show ip ospf neighbor"])
    if exit_code != 0:
        print("FAIL  OSPF on {0}: vtysh returned {1}".format(node, exit_code))
        print(output.strip())
        return False

    actual_count = count_full_neighbours(output)
    if actual_count != expected_count:
        print("FAIL  OSPF on {0}: {1} of {2} neighbours are Full".format(
            node, actual_count, expected_count))
        print(output.strip())
        return False

    print("OK    OSPF on {0}: {1} neighbour(s) Full".format(node, actual_count))
    return True


def check_ping(source, target, description):
    """Check that one host can reach an address."""
    command = [
        "ping",
        "-c", str(PING_COUNT),
        "-W", str(PING_TIMEOUT_SECONDS),
        target,
    ]
    exit_code, output = run_in_container(source, command)
    if exit_code != 0:
        print("FAIL  Ping {0} ({1} -> {2})".format(description, source, target))
        print(output.strip())
        return False

    print("OK    Ping {0} ({1} -> {2})".format(description, source, target))
    return True


def main():
    print("Verifying the standorte lab")
    print("")

    failures = 0

    print("OSPF adjacencies")
    for node in ["r-a", "wan", "r-b"]:
        expected_count = EXPECTED_NEIGHBOURS[node]
        if not check_ospf_neighbours(node, expected_count):
            failures = failures + 1

    print("")
    print("End to end reachability")
    for check in PING_CHECKS:
        if not check_ping(check["source"], check["target"], check["description"]):
            failures = failures + 1

    print("")
    if failures == 0:
        print("All checks passed.")
        return 0

    print("{0} check(s) failed.".format(failures))
    return 1


if __name__ == "__main__":
    sys.exit(main())
