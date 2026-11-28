import re


def setting(text,key):
    match=re.search(r"\["+re.escape(key)+r"\][^:\n]*:\s*([^\r\n]+)",text)
    if not match:
        raise ValueError(f"Missing setting [{key}]")
    return match[1].strip()


def installation(ref):
    for path in ref.parents:
        if (path/"AUTOCAM.CFG").is_file():
            break
    else:
        raise ValueError("Choose the reference in the extracted AutoCAM installation.")
    config=(path/"AUTOCAM.CFG").read_text(encoding="latin1")
    machine=(path/setting(config,"MC.1")).read_text(encoding="latin1")
    expected={"PP":"ANCA1","PS":".C1M","TRA":"YES","COD":"NO","INC":"NO"}
    if any(setting(machine,k).upper()!=v for k,v in expected.items()):
        raise ValueError("Unsupported machine profile.")
    for key,value in {"XTL":-15,"YTL":-15,"XTM":1285,"YTM":1285}.items():
        if float(setting(machine,key))!=value:
            raise ValueError(f"Unsupported travel [{key}].")
    for i in (1,2,3):
        for key,value in {"SXL":-115,"SXH":115,"SYH":100}.items():
            if float(setting(machine,f"{key}.{i}"))!=value:
                raise ValueError("Unsupported clamp exclusion configuration.")
    return path,(path/setting(machine,"TF")).read_bytes()


