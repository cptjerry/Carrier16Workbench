"""Ordered C1M operations for independent comparisons."""
import re


def check(condition, message):
    if not condition:
        raise ValueError(message)


def operations(program):
    result = []
    x = y = station = None
    lines = program.strip().splitlines()
    for i,line in enumerate(lines):
        if re.fullmatch(r"T(\d\d)\1M06",line):
            station = line[1:3]
        elif match := re.fullmatch(r"(?:X(-?[\d.]+))?(?:Y(-?[\d.]+))?",line):
            if match[1]:
                x = float(match[1])
            if match[2]:
                y = float(match[2])
        elif line == "M12":
            result.append(("hit",station,x,y))
        elif line == "G91":
            result.append(("move",x,y,lines[i:lines.index("G90",i)+1]))
            x = y = station = None
    return result


def tool_changes(program):
    return [line for line in program.splitlines() if re.fullmatch(r"/?T(\d\d)\1M06", line)]
