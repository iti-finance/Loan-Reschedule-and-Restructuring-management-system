"""Indian states and union territories for the state master (Settings > States).

Names in capitals as the LMS extract spells them; codes are the vehicle registration codes.
Migration 0012_india_states keeps its own frozen copy of this list.
"""

INDIA_STATES: list[tuple[str, str]] = [
    # 28 states
    ("ANDHRA PRADESH", "AP"), ("ARUNACHAL PRADESH", "AR"), ("ASSAM", "AS"), ("BIHAR", "BR"),
    ("CHHATTISGARH", "CG"), ("GOA", "GA"), ("GUJARAT", "GJ"), ("HARYANA", "HR"), ("HIMACHAL PRADESH", "HP"),
    ("JHARKHAND", "JH"), ("KARNATAKA", "KA"), ("KERALA", "KL"), ("MADHYA PRADESH", "MP"), ("MAHARASHTRA", "MH"),
    ("MANIPUR", "MN"), ("MEGHALAYA", "ML"), ("MIZORAM", "MZ"), ("NAGALAND", "NL"), ("ODISHA", "OD"),
    ("PUNJAB", "PB"), ("RAJASTHAN", "RJ"), ("SIKKIM", "SK"), ("TAMIL NADU", "TN"), ("TELANGANA", "TS"),
    ("TRIPURA", "TR"), ("UTTAR PRADESH", "UP"), ("UTTARAKHAND", "UK"), ("WEST BENGAL", "WB"),
    # 8 union territories
    ("ANDAMAN AND NICOBAR ISLANDS", "AN"), ("CHANDIGARH", "CH"),
    ("DADRA AND NAGAR HAVELI AND DAMAN AND DIU", "DD"), ("DELHI", "DL"), ("JAMMU AND KASHMIR", "JK"),
    ("LADAKH", "LA"), ("LAKSHADWEEP", "LD"), ("PUDUCHERRY", "PY"),
]
