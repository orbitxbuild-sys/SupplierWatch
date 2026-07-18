MOCK_TRADE_DATABASE = {
    # Tier-1 Supplier: VietPlastics Co. (VN)
    "vietplastics": [
        {
            "shipper_name": "Jiangsu Chemical Co.",
            "shipper_country": "CN",
            "shipper_city": "Jiangsu",
            "product_description": "POLYETHYLENE RESIN GRANULES",
            "hs_code": "390110",
            "shipment_date": "2026-05-10",
            "shipment_count": 8,
            "port_of_origin": "Shanghai Port",
            "port_of_destination": "Haiphong Port",
            "sources": ["importyeti", "volza"]
        },
        {
            "shipper_name": "Taiwan Resin Corp",
            "shipper_country": "TW",
            "shipper_city": "Kaohsiung",
            "product_description": "PLASTIC MATERIAL",  # Generic description, triggers industry LLM prompt
            "hs_code": "390110",
            "shipment_date": "2026-03-15",
            "shipment_count": 3,
            "port_of_origin": "Kaohsiung Port",
            "port_of_destination": "Haiphong Port",
            "sources": ["importyeti"]
        },
        {
            "shipper_name": "Singapore Polymers",
            "shipper_country": "SG",
            "shipper_city": "Singapore",
            "product_description": "SYNTHETIC RESIN",
            "hs_code": "390120",
            "shipment_date": "2025-04-10",  # Older than 1 year (w.r.t June 2026)
            "shipment_count": 1,
            "port_of_origin": "Singapore Port",
            "port_of_destination": "Haiphong Port",
            "sources": ["importyeti"]
        },
        {
            "shipper_name": "Ho Chi Minh Chemicals",
            "shipper_country": "VN",
            "shipper_city": "Ho Chi Minh",
            "product_description": "SPECIALTY RESINS",
            "hs_code": "390190",
            "shipment_date": "2026-04-20",
            "shipment_count": 2,
            "port_of_origin": "Vung Tau Port",
            "port_of_destination": "Haiphong Port",
            "sources": ["volza"]
        }
    ],
    # Tier-1 Supplier: Tamil Nadu Steel Ltd (IN)
    "tamil nadu steel": [
        {
            "shipper_name": "Hebei Iron & Steel Group",
            "shipper_country": "CN",
            "shipper_city": "Tangshan",
            "product_description": "STRUCTURAL STEEL BEAM",
            "hs_code": "721633",
            "shipment_date": "2026-05-18",
            "shipment_count": 12,
            "port_of_origin": "Tianjin Port",
            "port_of_destination": "Chennai Port",
            "sources": ["importyeti", "volza"]
        },
        {
            "shipper_name": "Nippon Steel Corp",
            "shipper_country": "JP",
            "shipper_city": "Muroran",
            "product_description": "ALLOY STEEL SHEETS",
            "hs_code": "722540",
            "shipment_date": "2026-04-05",
            "shipment_count": 6,
            "port_of_origin": "Yokohama Port",
            "port_of_destination": "Chennai Port",
            "sources": ["importyeti"]
        },
        {
            "shipper_name": "Jiangsu Province Import Export Trading Co. Ltd",  # Triggers Trading Company LLM prompt
            "shipper_country": "CN",
            "shipper_city": "Nanjing",
            "product_description": "STEEL FITTINGS",
            "hs_code": "730799",
            "shipment_date": "2026-05-01",
            "shipment_count": 4,
            "port_of_origin": "Shanghai Port",
            "port_of_destination": "Chennai Port",
            "sources": ["volza"]
        }
    ],
    # Tier-2 Supplier: Jiangsu Chemical Co. (CN) (supplying Tier-3)
    "jiangsu chemical": [
        {
            "shipper_name": "Inner Mongolia Chemical Group",
            "shipper_country": "CN",
            "shipper_city": "Hohhot",
            "product_description": "CALCIUM CARBIDE RAW",
            "hs_code": "284910",
            "shipment_date": "2026-05-02",
            "shipment_count": 15,
            "port_of_origin": "Tianjin Port",
            "port_of_destination": "Shanghai Port",
            "sources": ["importyeti", "volza"]
        },
        {
            "shipper_name": "Shenzhen Catalyst Corp",
            "shipper_country": "CN",
            "shipper_city": "Shenzhen",
            "product_description": "CHEMICAL CATALYSTS",
            "hs_code": "381519",
            "shipment_date": "2026-01-20",
            "shipment_count": 5,
            "port_of_origin": "Shenzhen Port",
            "port_of_destination": "Shanghai Port",
            "sources": ["volza"]
        }
    ],
    # Tier-2 Supplier: Taiwan Resin Corp (TW)
    "taiwan resin": [
        {
            "shipper_name": "Formosa Petrochemical",
            "shipper_country": "TW",
            "shipper_city": "Mailiao",
            "product_description": "ETHYLENE MONOMER RAW",
            "hs_code": "290121",
            "shipment_date": "2026-05-12",
            "shipment_count": 20,
            "port_of_origin": "Kaohsiung Port",
            "port_of_destination": "Kaohsiung Port",
            "sources": ["importyeti"]
        }
    ],
    # Tier-2 Supplier: Singapore Polymers (SG)
    "singapore polymers": [
        {
            "shipper_name": "PetroChemical Corporation of Singapore",
            "shipper_country": "SG",
            "shipper_city": "Singapore",
            "product_description": "PROPYLENE MONOMER RAW",
            "hs_code": "290122",
            "shipment_date": "2025-05-01",
            "shipment_count": 4,
            "port_of_origin": "Singapore Port",
            "port_of_destination": "Singapore Port",
            "sources": ["importyeti"]
        }
    ],
    # Tier-2 Supplier: Hebei Iron & Steel Group (CN)
    "hebei iron & steel": [
        {
            "shipper_name": "BHP Billiton Iron Ore",
            "shipper_country": "AU",
            "shipper_city": "Port Hedland",
            "product_description": "IRON ORE FINE",
            "hs_code": "260111",
            "shipment_date": "2026-05-22",
            "shipment_count": 25,
            "port_of_origin": "Port Hedland",
            "port_of_destination": "Tianjin Port",
            "sources": ["importyeti", "volza"]
        },
        {
            "shipper_name": "Rio Tinto Mines",
            "shipper_country": "AU",
            "shipper_city": "Dampier",
            "product_description": "IRON ORE LUMP",
            "hs_code": "260111",
            "shipment_date": "2026-04-18",
            "shipment_count": 18,
            "port_of_origin": "Dampier Port",
            "port_of_destination": "Tianjin Port",
            "sources": ["importyeti"]
        }
    ],
    # Middleman: Jiangsu Province Import Export Trading Co. Ltd (CN)
    "jiangsu province import export trading": [
        {
            "shipper_name": "Shanxi Steel Casting Co.",
            "shipper_country": "CN",
            "shipper_city": "Taiyuan",
            "product_description": "RAW IRON CASTINGS",
            "hs_code": "721610",
            "shipment_date": "2026-05-05",
            "shipment_count": 10,
            "port_of_origin": "Qingdao Port",
            "port_of_destination": "Shanghai Port",
            "sources": ["importyeti", "volza"]
        }
    ]
}
