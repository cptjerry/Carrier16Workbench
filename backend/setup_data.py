"""Machine setup recorded by the Carrier 16 ANCA1 postprocessor."""
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)


PREAMBLE = ["G51", "G71", "G90", "F10000", "G59P10011", "G0X1275.Y1270.", "M60", "M0"]
CLAMP_LOAD = ["(LOAD JOB)", "M61"]


def validate_clamps(clamps):
    require(100 <= clamps[0] <= 800 and 250 <= clamps[1] <= 950 and clamps[1]-clamps[0] >= 150,
            "Clamp settings outside Carrier 16 limits.")


def load_setup(path):
    return parse_setup(path.read_bytes().decode("ascii").strip().splitlines())


def parse_setup(lines):
    require(len(lines) >= 17 and re.fullmatch(r"\([A-Za-z0-9 _-]+\)", lines[0]),
            "Expected an archived Carrier 16 job.")
    require(lines[1:9] == PREAMBLE, "Unrecognised setup.")
    match = re.fullmatch(r"\(SET CLAMPS AT (\d+(?:\.\d+)?), (\d+(?:\.\d+)?)\)", lines[9])
    require(match and lines[10:12] == CLAMP_LOAD, "Unexpected clamp setup.")
    clamps = tuple(map(float, match.groups()))
    validate_clamps(clamps)
    index = 12
    tools = {}
    while index < len(lines) and lines[index].startswith("/T"):
        setup = re.fullmatch(r"/T(\d\d)\1M06", lines[index])
        require(setup and index+2 < len(lines) and lines[index+1] == "/M0", "Unexpected station setup.")
        comment = lines[index+2]
        station = re.fullmatch(r"\(FIT [A-Z0-9 ./X-]* IN STN T(\d\d)(?: AT ANGLE [\d.]+)?\)", comment)
        require(station and 1 <= int(station[1]) <= 16, "Unknown tool setup comment.")
        diameter = re.fullmatch(r"\(FIT (\d+(?:\.\d+)?)\s*MM (?:ROUND/?|HOLE) IN STN T(\d\d)(?: AT ANGLE [\d.]+)?\)", comment)
        if diameter:
            size = float(diameter[1])
            require(size > 0 and size not in tools and diameter[2] not in tools.values(), "Ambiguous tool setup.")
            tools[size] = diameter[2]
        index += 3
    require(index < len(lines) and re.fullmatch(r"T(\d\d)\1M06", lines[index])
            and lines[-2:] == ["G0X1275.Y1270.", "M2"], "Unsupported reference program.")
    return lines[1:index], clamps, tools


