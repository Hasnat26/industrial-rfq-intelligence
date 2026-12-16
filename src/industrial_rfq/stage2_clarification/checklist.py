"""Checklists used by the stage 2 clarification review.

Each check names the words that show an RFQ covers the topic. Matching is
case-insensitive and whole-word, so the lists favour specific engineering
terms over generic ones.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProjectCheck:
    """One topic every RFQ should settle before a vendor can price it."""

    key: str
    topic: str
    question: str
    why: str
    blocking: bool
    aliases: tuple[str, ...]


PROJECT_CHECKLIST: tuple[ProjectCheck, ...] = (
    ProjectCheck(
        "scope",
        "Scope of supply and battery limits",
        "Please confirm the scope of supply, the battery limits and the items "
        "excluded from the vendor's scope.",
        "Price and responsibility depend on where the vendor's scope starts and ends.",
        True,
        ("scope of supply", "scope of work", "battery limit", "battery limits",
         "exclusions", "excluded", "terminal point", "terminal points"),
    ),
    ProjectCheck(
        "standards",
        "Applicable codes and standards",
        "Please list the codes, standards and customer specifications that apply.",
        "Design, testing and certification costs follow the applicable standards.",
        False,
        ("IEC", "IEEE", "ISO", "NFPA", "ANSI", "ASME", "API", "BS EN", "standard",
         "standards", "specification"),
    ),
    ProjectCheck(
        "delivery_terms",
        "Delivery terms and delivery place",
        "Please confirm the delivery terms (Incoterms) and the named place of delivery.",
        "Freight, insurance, duties and risk transfer change the offer price.",
        True,
        ("incoterms", "EXW", "FCA", "FOB", "CFR", "CIF", "CPT", "CIP", "DAP", "DPU",
         "DDP", "delivery place", "place of delivery", "delivered to"),
    ),
    ProjectCheck(
        "schedule",
        "Delivery schedule and key dates",
        "Please confirm the required delivery date or schedule and any milestone dates.",
        "Lead time, resourcing and expediting cost depend on the required dates.",
        True,
        ("delivery schedule", "delivery date", "delivery time", "lead time",
         "completion date", "schedule", "milestone"),
    ),
    ProjectCheck(
        "testing",
        "Factory and site acceptance tests",
        "Please confirm the FAT and SAT requirements, including witness, location and "
        "test procedure expectations.",
        "Witnessed tests add time, travel and test-equipment cost.",
        False,
        ("FAT", "SAT", "factory acceptance", "site acceptance", "witness test",
         "inspection and test", "ITP"),
    ),
    ProjectCheck(
        "documentation",
        "Documentation and drawings",
        "Please list the documents and drawings required, their format and the "
        "approval cycle.",
        "Engineering hours depend on the document list and the review cycles.",
        False,
        ("documentation", "documents", "drawings", "datasheet", "data sheet",
         "manuals", "as-built", "VDRL", "document list"),
    ),
    ProjectCheck(
        "site_conditions",
        "Site and ambient conditions",
        "Please confirm the site conditions: ambient temperature, humidity, altitude, "
        "indoor or outdoor installation and hazardous area classification.",
        "Equipment ratings, enclosures and derating depend on the site conditions.",
        False,
        ("ambient", "altitude", "humidity", "indoor", "outdoor", "hazardous area",
         "site conditions", "ATEX", "IECEx", "zone 1", "zone 2"),
    ),
    ProjectCheck(
        "warranty",
        "Warranty period",
        "Please confirm the required warranty period and when it starts.",
        "A longer or differently started warranty changes the risk allowance in the price.",
        True,
        ("warranty", "guarantee", "defects liability"),
    ),
    ProjectCheck(
        "payment",
        "Payment terms",
        "Please confirm the payment terms, including advance, milestones and retention.",
        "Payment terms set the financing cost carried in the offer.",
        True,
        ("payment terms", "payment term", "payment", "advance payment", "letter of credit", "L/C",
         "retention", "payment schedule"),
    ),
    ProjectCheck(
        "liquidated_damages",
        "Liquidated damages",
        "Please confirm whether liquidated damages apply, their rate and their cap.",
        "Liquidated damages are a direct commercial risk the offer has to price.",
        True,
        ("liquidated damages", "LD", "LDs", "penalty", "penalties", "delay damages"),
    ),
)


PARAMETER_ALIASES: dict[str, tuple[str, ...]] = {
    # LV motor
    "rated_power": ("rated power", "power rating", "kW", "HP", "motor power"),
    "rated_voltage": ("rated voltage", "voltage", "V AC", "VAC", "kV", "400 V", "415 V"),
    "frequency": ("frequency", "Hz"),
    "speed": ("speed", "rpm", "poles", "pole"),
    "current": ("rated current", "current", "amps"),
    "efficiency_class": ("efficiency class", "IE1", "IE2", "IE3", "IE4", "IE5", "efficiency"),
    "ingress_protection": ("ingress protection", "IP54", "IP55", "IP65", "IP66", "IP67",
                           "IP rating", "enclosure rating"),
    # VFD
    "rated_current": ("rated current", "output current", "current rating", "amps"),
    "overload": ("overload", "heavy duty", "normal duty", "% for 60 s"),
    # PLC
    "controller_type": ("controller", "PLC", "CPU", "processor"),
    "safety_rating": ("SIL", "safety integrity", "safety PLC", "SIS", "IEC 61508", "IEC 61511"),
    "communication": ("Profibus", "Profinet", "Modbus", "EtherNet/IP", "OPC", "IEC 61850",
                      "communication", "protocol"),
    "io_capacity": ("I/O", "IO count", "inputs", "outputs", "DI", "DO", "AI", "AO"),
    "redundancy": ("redundancy", "redundant", "hot standby"),
    # Instrumentation
    "measurement": ("measurement", "flow", "pressure", "level", "temperature", "analyser",
                    "analyzer"),
    "range": ("range", "span", "measuring range"),
    "accuracy": ("accuracy", "uncertainty", "% of span", "% of reading"),
    "process_connection": ("process connection", "flange", "flanged", "threaded", "NPT",
                           "tri-clamp"),
    # Valve
    "valve_type": ("ball valve", "gate valve", "globe valve", "butterfly valve",
                   "check valve", "control valve", "valve type"),
    "nominal_size": ("DN", "NPS", "nominal size", "inch"),
    "pressure_class": ("PN", "class 150", "class 300", "class 600", "pressure class",
                       "pressure rating"),
    "body_material": ("body material", "carbon steel", "stainless steel", "SS316", "WCB",
                      "CF8M", "cast iron", "ductile iron"),
    "actuation": ("actuator", "actuated", "pneumatic", "electric actuator",
                  "gear operated"),
    # Switchgear
    "voltage": ("rated voltage", "voltage", "kV", "V AC", "VAC"),
    "short_circuit": ("short-circuit", "short circuit", "kA", "withstand"),
    "protection": ("protection relay", "protection", "relay", "IEC 61850"),
    # DCS / automation system
    "io_count": ("I/O count", "IO count", "I/O list", "IO list", "I/O points", "IO points",
                 "tag count", "signals"),
    "controller_redundancy": ("controller redundancy", "redundant controller",
                              "redundant controllers", "redundant CPU", "hot standby",
                              "1oo2", "2oo3"),
    "operator_stations": ("operator station", "operator stations", "engineering station",
                          "engineering workstation", "HMI", "operator workstation",
                          "operator console"),
    "network_redundancy": ("network redundancy", "redundant network", "dual network",
                           "ring topology", "PRP", "redundant switches"),
    "historian": ("historian", "history server", "data storage", "trend storage",
                  "information manager"),
    "third_party_interfaces": ("third-party", "third party", "Modbus", "OPC", "OPC UA",
                               "Profibus", "Profinet", "IEC 61850", "interface"),
    "cybersecurity": ("cybersecurity", "cyber security", "IEC 62443", "antivirus",
                      "patch management", "firewall", "hardening"),
    "migration_scope": ("migration", "existing system", "brownfield", "upgrade",
                        "replacement", "retrofit", "cutover", "hot cutover"),
}


AMBIGUITY_MARKERS: tuple[str, ...] = (
    "TBD", "TBC", "TBA", "to be decided", "to be confirmed", "to be advised",
    "to be agreed", "as required", "as per site", "approximately", "approx",
    "later stage", "by others", "if required", "where applicable",
)
