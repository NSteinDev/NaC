#!/usr/bin/env python3
"""Verify the state of the two-site Containerlab topology.

The script checks two things, in this order:

1. Every FRR router has reached the OSPF adjacencies it is supposed to
   have (state "Full"). OSPF needs a moment after a configuration
   change, so the script polls until the topology has converged or the
   timeout is reached.
2. Both site hosts can reach each other end to end.

It talks to the lab through "docker exec", so no SSH daemon is needed
inside the containers. The exit code is 0 when all checks pass and 1
when at least one check fails, which makes the script usable in CI.
"""

import subprocess
import sys
import time

# Containerlab prefixes every container with "clab-" and the lab name
# from lab/standorte.clab.yml.
CONTAINER_PREFIX = "clab-standorte-"

# The routers, in the order they should be reported.
ROUTERS = ["r-a", "wan", "r-b"]

# Number of OSPF neighbours each router is expected to have.
# r-a and r-b each face the transit router, wan faces both of them.
EXPECTED_NEIGHBOURS = {
    "r-a": 1,
    "wan": 2,
    "r-b": 1,
}

# An adjacency goes from Init over 2-Way and ExStart to Full. With the
# default hello interval of 10 seconds this takes well under a minute,
# so the timeout below is generous on purpose.
CONVERGENCE_TIMEOUT_SECONDS = 120
POLL_INTERVAL_SECONDS = 5

# End to end reachability between the two site hosts.
PING_CHECKS = [
    {"source": "pc-a", "target": "10.2.2.10", "description": "site A host to site B host"},
    {"source": "pc-b", "target": "10.1.1.10", "description": "site B host to site A host"},
]

PING_COUNT = 3
PING_TIMEOUT_SECONDS = 2

# An established adjacency does not mean the routes are already in the
# forwarding table: the SPF run happens right after. The first ping can
# therefore fail on a freshly configured lab, so it is retried.
PING_ATTEMPTS = 6
PING_RETRY_INTERVAL_SECONDS = 5


def run_in_container(node, command):
    """Run a command inside a lab container.

    Returns the exit code, the standard output and the standard error
    as three separate values.
    """
    container = CONTAINER_PREFIX + node
    full_command = ["docker", "exec", container] + command
    result = subprocess.run(
        full_command,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout, result.stderr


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


def read_neighbour_state(node):
    """Ask one router about its OSPF neighbours.

    Returns the number of established adjacencies and the raw output,
    which is printed when a check fails.
    """
    exit_code, stdout, stderr = run_in_container(
        node, ["vtysh", "-c", "show ip ospf neighbor"])
    if exit_code != 0:
        return -1, stdout + stderr
    return count_full_neighbours(stdout), stdout


def wait_for_convergence():
    """Poll all routers until OSPF has converged or the timeout is hit.

    Returns a dictionary with the last reading per router: the number
    of established adjacencies and the raw output.
    """
    deadline = time.monotonic() + CONVERGENCE_TIMEOUT_SECONDS
    announced_waiting = False

    while True:
        readings = {}
        everything_converged = True

        for node in ROUTERS:
            actual_count, output = read_neighbour_state(node)
            readings[node] = {"count": actual_count, "output": output}
            if actual_count != EXPECTED_NEIGHBOURS[node]:
                everything_converged = False

        if everything_converged:
            return readings

        if time.monotonic() >= deadline:
            return readings

        if not announced_waiting:
            print("Waiting for OSPF to converge, up to {0} seconds".format(
                CONVERGENCE_TIMEOUT_SECONDS))
            announced_waiting = True

        time.sleep(POLL_INTERVAL_SECONDS)


def report_ospf(readings):
    """Print one line per router and count the failures."""
    failures = 0

    for node in ROUTERS:
        expected_count = EXPECTED_NEIGHBOURS[node]
        actual_count = readings[node]["count"]

        if actual_count == expected_count:
            print("OK    OSPF on {0}: {1} neighbour(s) Full".format(node, actual_count))
            continue

        failures = failures + 1
        if actual_count < 0:
            print("FAIL  OSPF on {0}: vtysh could not be reached".format(node))
        else:
            print("FAIL  OSPF on {0}: {1} of {2} neighbours are Full".format(
                node, actual_count, expected_count))
        print(readings[node]["output"].strip())

    return failures


def check_ping(source, target, description):
    """Check that one host can reach an address, retrying while routes settle."""
    command = [
        "ping",
        "-c", str(PING_COUNT),
        "-W", str(PING_TIMEOUT_SECONDS),
        target,
    ]

    attempt = 1
    announced_waiting = False

    while True:
        exit_code, stdout, stderr = run_in_container(source, command)

        if exit_code == 0:
            print("OK    Ping {0} ({1} -> {2})".format(description, source, target))
            return True

        if attempt >= PING_ATTEMPTS:
            print("FAIL  Ping {0} ({1} -> {2})".format(description, source, target))
            print((stdout + stderr).strip())
            return False

        if not announced_waiting:
            print("Waiting for the routes to be installed, retrying the ping")
            announced_waiting = True

        attempt = attempt + 1
        time.sleep(PING_RETRY_INTERVAL_SECONDS)


def main():
    print("Verifying the standorte lab")
    print("")

    failures = 0

    print("OSPF adjacencies")
    readings = wait_for_convergence()
    failures = failures + report_ospf(readings)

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
