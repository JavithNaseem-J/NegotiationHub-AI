"""Read-only preloaded synthetic tail-spend demo scenarios and vendor personas."""

from __future__ import annotations

from pydantic import BaseModel

from app.domain.guardrails import BuyerRules, PaymentTerm
from app.domain.scoring import ScoringPreset


class VendorPersona(BaseModel):
    """Synthetic supplier profile used by AI negotiation and demo presets."""

    vendor_key: str
    vendor_name: str
    style: str
    opening_unit_price: float
    floor_unit_price: float
    typical_delivery_days: int
    preferred_payment_terms: PaymentTerm


class DemoScenario(BaseModel):
    """Preconfigured tail-spend RFQ ready for 1-click sandbox demos."""

    key: str
    title: str
    item_name: str
    quantity: int
    buyer_rules: BuyerRules
    preferred_payment_term: PaymentTerm
    default_preset: ScoringPreset
    vendors: tuple[VendorPersona, ...]


_DEMO_SCENARIOS: dict[str, DemoScenario] = {
    "ergonomic-chairs": DemoScenario(
        key="ergonomic-chairs",
        title="200 Ergonomic Mesh Office Chairs",
        item_name="Ergonomic Mesh Office Chairs",
        quantity=200,
        buyer_rules=BuyerRules(
            target_unit_price=160.0,
            max_unit_price=180.0,
            max_delivery_days=14,
            allowed_payment_terms=("NET_60", "NET_30", "NET_15"),
        ),
        preferred_payment_term="NET_30",
        default_preset=ScoringPreset.BALANCED,
        vendors=(
            VendorPersona(
                vendor_key="alpha_supply",
                vendor_name="Alpha Office Supply",
                style="Flexible multi-term trader: concedes price for Net-15 or volume commitment.",
                opening_unit_price=184.0,
                floor_unit_price=162.0,
                typical_delivery_days=9,
                preferred_payment_terms="NET_30",
            ),
            VendorPersona(
                vendor_key="swift_seating",
                vendor_name="Swift Seating Co.",
                style="Fast-delivery specialist: holds firmer price for 5-day shipping.",
                opening_unit_price=179.0,
                floor_unit_price=169.0,
                typical_delivery_days=5,
                preferred_payment_terms="NET_15",
            ),
            VendorPersona(
                vendor_key="apex_wholesale",
                vendor_name="Apex Wholesale Group",
                style="Strict floor negotiator: walks away quickly if pushed below $177/unit.",
                opening_unit_price=188.0,
                floor_unit_price=177.0,
                typical_delivery_days=13,
                preferred_payment_terms="NET_30",
            ),
        ),
    ),
    "corrugated-packaging": DemoScenario(
        key="corrugated-packaging",
        title="5,000 Custom Shipping Cartons",
        item_name="Double-Wall Corrugated Shipping Cartons",
        quantity=5000,
        buyer_rules=BuyerRules(
            target_unit_price=1.80,
            max_unit_price=2.20,
            max_delivery_days=10,
            allowed_payment_terms=("NET_60", "NET_45", "NET_30", "NET_15"),
        ),
        preferred_payment_term="NET_30",
        default_preset=ScoringPreset.LOWEST_COST,
        vendors=(
            VendorPersona(
                vendor_key="packright",
                vendor_name="PackRight Direct",
                style="High-volume discounter: opens high, yields steadily toward $1.84 on Net-30.",
                opening_unit_price=2.25,
                floor_unit_price=1.84,
                typical_delivery_days=8,
                preferred_payment_terms="NET_30",
            ),
            VendorPersona(
                vendor_key="boxcraft",
                vendor_name="BoxCraft Logistics",
                style="Speed-focused regional supplier offering 4-day turnaround.",
                opening_unit_price=2.18,
                floor_unit_price=1.98,
                typical_delivery_days=4,
                preferred_payment_terms="NET_15",
            ),
            VendorPersona(
                vendor_key="metro_paper",
                vendor_name="Metro Paperworks",
                style="Terms trader: offers Net-60 cashflow terms if price stays near $1.95.",
                opening_unit_price=2.14,
                floor_unit_price=1.92,
                typical_delivery_days=9,
                preferred_payment_terms="NET_60",
            ),
        ),
    ),
    "warehouse-scanners": DemoScenario(
        key="warehouse-scanners",
        title="40 Rugged Barcode Scanners",
        item_name="Wireless 2D Warehouse Barcode Scanners",
        quantity=40,
        buyer_rules=BuyerRules(
            target_unit_price=240.0,
            max_unit_price=275.0,
            max_delivery_days=7,
            allowed_payment_terms=("NET_30", "NET_15"),
        ),
        preferred_payment_term="NET_30",
        default_preset=ScoringPreset.FASTEST_DELIVERY,
        vendors=(
            VendorPersona(
                vendor_key="rapid_gear",
                vendor_name="RapidGear Tech",
                style="Next-day fulfillment specialist with moderate price flexibility.",
                opening_unit_price=278.0,
                floor_unit_price=256.0,
                typical_delivery_days=2,
                preferred_payment_terms="NET_15",
            ),
            VendorPersona(
                vendor_key="barcodes_plus",
                vendor_name="Barcodes Plus",
                style="Balanced value distributor willing to meet Net-30 around $245.",
                opening_unit_price=270.0,
                floor_unit_price=245.0,
                typical_delivery_days=5,
                preferred_payment_terms="NET_30",
            ),
            VendorPersona(
                vendor_key="pacific_it",
                vendor_name="Pacific IT Resellers",
                style="Slow-lead wholesaler that struggles to meet tight delivery ceilings.",
                opening_unit_price=268.0,
                floor_unit_price=242.0,
                typical_delivery_days=8,
                preferred_payment_terms="NET_30",
            ),
        ),
    ),
    "developer-laptops": DemoScenario(
        key="developer-laptops",
        title="30 Developer Laptops",
        item_name="32 GB Developer Laptops",
        quantity=30,
        buyer_rules=BuyerRules(
            target_unit_price=950.0,
            max_unit_price=1050.0,
            max_delivery_days=14,
            allowed_payment_terms=("NET_30", "NET_15"),
        ),
        preferred_payment_term="NET_30",
        default_preset=ScoringPreset.LOWEST_COST,
        vendors=(
            VendorPersona(
                vendor_key="circuit_direct",
                vendor_name="Circuit Direct",
                style="Flexible volume supplier with standard delivery.",
                opening_unit_price=1040.0,
                floor_unit_price=925.0,
                typical_delivery_days=9,
                preferred_payment_terms="NET_30",
            ),
            VendorPersona(
                vendor_key="vertex_pro",
                vendor_name="Vertex Pro Systems",
                style="Firm premium supplier with fast delivery and limited price flexibility.",
                opening_unit_price=1190.0,
                floor_unit_price=1100.0,
                typical_delivery_days=3,
                preferred_payment_terms="NET_30",
            ),
            VendorPersona(
                vendor_key="workbench_tech",
                vendor_name="Workbench Tech",
                style="Regional supplier with shorter lead times and tighter pricing.",
                opening_unit_price=1045.0,
                floor_unit_price=1015.0,
                typical_delivery_days=6,
                preferred_payment_terms="NET_15",
            ),
        ),
    ),
    "industrial-label-rolls": DemoScenario(
        key="industrial-label-rolls",
        title="1,200 Industrial Label Rolls",
        item_name="Industrial Thermal Label Rolls",
        quantity=1200,
        buyer_rules=BuyerRules(
            target_unit_price=10.0,
            max_unit_price=14.0,
            max_delivery_days=10,
            allowed_payment_terms=("NET_60", "NET_30"),
        ),
        preferred_payment_term="NET_60",
        default_preset=ScoringPreset.BALANCED,
        vendors=(
            VendorPersona(
                vendor_key="stockmark",
                vendor_name="Stockmark Labels",
                style="Flexible volume supplier with standard payment terms.",
                opening_unit_price=12.0,
                floor_unit_price=11.0,
                typical_delivery_days=6,
                preferred_payment_terms="NET_30",
            ),
            VendorPersona(
                vendor_key="warehouse_print",
                vendor_name="Warehouse Print Supply",
                style="Flexible volume supplier with extended payment terms.",
                opening_unit_price=12.0,
                floor_unit_price=11.0,
                typical_delivery_days=6,
                preferred_payment_terms="NET_60",
            ),
        ),
    ),
    "rush-safety-gloves": DemoScenario(
        key="rush-safety-gloves",
        title="600 Rush Safety Gloves",
        item_name="Cut-Resistant Safety Gloves",
        quantity=600,
        buyer_rules=BuyerRules(
            target_unit_price=7.0,
            max_unit_price=8.0,
            max_delivery_days=3,
            allowed_payment_terms=("NET_30",),
        ),
        preferred_payment_term="NET_30",
        default_preset=ScoringPreset.FASTEST_DELIVERY,
        vendors=(
            VendorPersona(
                vendor_key="shieldline",
                vendor_name="Shieldline Supply",
                style="Firm supplier with available stock and rush pricing.",
                opening_unit_price=10.50,
                floor_unit_price=9.50,
                typical_delivery_days=2,
                preferred_payment_terms="NET_30",
            ),
            VendorPersona(
                vendor_key="gripworks",
                vendor_name="Gripworks Industrial",
                style="Firm regional supplier with a smaller rush premium.",
                opening_unit_price=9.75,
                floor_unit_price=8.65,
                typical_delivery_days=3,
                preferred_payment_terms="NET_30",
            ),
        ),
    ),
}


def list_demo_scenarios() -> list[DemoScenario]:
    """Return all built-in preloaded synthetic demo scenarios."""
    return list(_DEMO_SCENARIOS.values())


def get_demo_scenario(key: str) -> DemoScenario:
    """Return one preloaded demo scenario by key or raise KeyError."""
    if key not in _DEMO_SCENARIOS:
        raise KeyError(f"Unknown demo scenario: {key}")
    return _DEMO_SCENARIOS[key]
