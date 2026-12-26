"""Independent integer oracle for the WASM boundary."""
import sys


def decision(base, score, floor, price, credit, verified, shadow):
    if verified != 1 or min(base, score, floor) < 0 or max(base, score, floor) > 10**9:
        return 0, 0
    if score <= base + floor:
        return 0, 0
    if shadow or not 0 < price <= credit <= 10**9:
        return 1, 0
    return 1, price


if __name__ == "__main__":
    for line in sys.stdin:
        print(*decision(*map(int, line.split())))
