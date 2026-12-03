"""
=============================================================================
synthetic_data_generator.py
Generador de dataset sintético — 500,000 documentos JSON
Formato: 3 niveles de anidamiento, ~3 ítems por pedido
IT2iD Bases de Datos en la Nube — Benchmark MongoDB vs PostgreSQL JSONB
=============================================================================

Uso:
    python synthetic_data_generator.py
    python synthetic_data_generator.py --records 500000 --output orders.json
    python synthetic_data_generator.py --batch-size 5000 --seed 42
"""

import argparse
import json
import random
import uuid
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

# Instalación automática de dependencias faltantes
import subprocess, sys

def ensure_packages():
    required = ["faker", "tqdm"]
    for pkg in required:
        try:
            __import__(pkg)
        except ImportError:
            print(f"[setup] Instalando {pkg}...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", pkg, "-q"])

ensure_packages()

from faker import Faker
from tqdm import tqdm

# =============================================================================
# Constantes del dataset
# =============================================================================
COUNTRIES = ["MX", "US", "CO", "AR", "BR", "CL", "PE", "EC", "VE", "BO"]
COUNTRY_STATES = {
    "MX": ["CDMX", "Jalisco", "NL", "Puebla", "Veracruz"],
    "US": ["CA", "TX", "NY", "FL", "IL"],
    "CO": ["Cundinamarca", "Antioquia", "Valle", "Atlántico"],
    "AR": ["Buenos Aires", "Córdoba", "Santa Fe", "Mendoza"],
    "BR": ["SP", "RJ", "MG", "RS", "BA"],
    "CL": ["RM", "Valparaíso", "Biobío", "Araucanía"],
    "PE": ["Lima", "Arequipa", "La Libertad", "Cusco"],
    "EC": ["Pichincha", "Guayas", "Azuay", "Manabí"],
    "VE": ["Caracas", "Zulia", "Miranda", "Carabobo"],
    "BO": ["La Paz", "Santa Cruz", "Cochabamba", "Oruro"],
}
TIERS = ["gold", "silver", "bronze", "platinum"]
SEGMENTS = ["B2B", "B2C", "B2G"]
CATEGORIES = ["electronics", "clothing", "food", "sports", "books", "home", "beauty", "toys", "automotive", "health"]
BRANDS = ["BrandA", "BrandB", "BrandC", "BrandD", "BrandE", "BrandF", "GenericX", "PremiumY", "EcoZ"]
PAYMENT_METHODS = ["credit_card", "debit_card", "paypal", "crypto", "bank_transfer", "cash_on_delivery"]
PAYMENT_STATUSES = ["completed", "pending", "failed", "refunded", "processing"]
CHANNELS = ["web", "mobile_ios", "mobile_android", "api", "pos", "marketplace"]
DISCOUNT_TYPES = ["percentage", "fixed", "coupon", "loyalty"]

# =============================================================================
# Generadores por campo
# =============================================================================

def gen_sku(fake: Faker) -> str:
    return f"SKU-{fake.bothify('??###??').upper()}"

def gen_coordinates():
    return {
        "lat": round(random.uniform(-55.0, 55.0), 6),
        "lon": round(random.uniform(-180.0, 180.0), 6)
    }

def gen_customer(fake: Faker) -> dict:
    country = random.choice(COUNTRIES)
    states = COUNTRY_STATES.get(country, ["State1", "State2"])
    return {
        "id": str(uuid.uuid4()),
        "tier": random.choice(TIERS),
        "segment": random.choice(SEGMENTS),
        "geo": {
            "country": country,
            "state": random.choice(states),
            "city": fake.city(),
            "zip": fake.postcode(),
            "coordinates": gen_coordinates()
        }
    }

def gen_item(fake: Faker) -> dict:
    qty = random.randint(1, 10)
    price = round(random.uniform(5.0, 500.0), 2)
    tax_pct = round(random.choice([0.08, 0.10, 0.13, 0.16, 0.19, 0.21]), 2)
    discount_count = random.randint(0, 2)
    discounts = []
    for _ in range(discount_count):
        disc_type = random.choice(DISCOUNT_TYPES)
        discounts.append({
            "type": disc_type,
            "value": round(random.uniform(1.0, 30.0), 2) if disc_type == "fixed"
                     else round(random.uniform(0.05, 0.40), 2)
        })
    return {
        "sku": gen_sku(fake),
        "category": random.choice(CATEGORIES),
        "brand": random.choice(BRANDS),
        "qty": qty,
        "price": price,
        "tax_pct": tax_pct,
        "discounts": discounts
    }

def gen_payment(items: list) -> dict:
    subtotal = round(sum(i["qty"] * i["price"] for i in items), 2)
    tax = round(sum(i["qty"] * i["price"] * i["tax_pct"] for i in items), 2)
    discount_total = round(sum(
        (i["price"] * d["value"] if d["type"] == "percentage" else d["value"])
        for i in items for d in i["discounts"]
    ), 2)
    final_total = round(max(0.0, subtotal + tax - discount_total), 2)
    return {
        "method": random.choice(PAYMENT_METHODS),
        "status": random.choices(
            PAYMENT_STATUSES,
            weights=[0.65, 0.15, 0.08, 0.07, 0.05]  # Mayoría "completed"
        )[0],
        "transaction_id": str(uuid.uuid4()),
        "gateway_latency_ms": random.randint(50, 2000),
        "totals": {
            "subtotal": subtotal,
            "tax": tax,
            "discount": discount_total,
            "final_total": final_total
        }
    }

def gen_metadata(fake: Faker) -> dict:
    return {
        "channel": random.choice(CHANNELS),
        "user_agent": fake.user_agent(),
        "session_id": str(uuid.uuid4()),
        "flags": {
            "is_first_order": random.random() < 0.15,
            "used_coupon": random.random() < 0.25,
            "loyalty_member": random.random() < 0.40,
            "newsletter_opt_in": random.random() < 0.55
        }
    }

def gen_timestamp(start_year: int = 2025, end_year: int = 2026) -> str:
    """Genera timestamp ISO-8601 en UTC dentro del rango dado."""
    start = datetime(start_year, 1, 1, tzinfo=timezone.utc)
    end = datetime(end_year, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    delta = end - start
    random_seconds = random.randint(0, int(delta.total_seconds()))
    dt = start + timedelta(seconds=random_seconds)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

def generate_order(fake: Faker) -> dict:
    """Genera un documento de pedido completo con 3 niveles de anidamiento."""
    num_items = max(1, round(random.gauss(3, 1.2)))  # ~3 ítems promedio
    num_items = min(max(num_items, 1), 8)
    items = [gen_item(fake) for _ in range(num_items)]
    return {
        "order_id": str(uuid.uuid4()),
        "timestamp": gen_timestamp(),
        "customer": gen_customer(fake),
        "items": items,
        "payment": gen_payment(items),
        "metadata": gen_metadata(fake)
    }

# =============================================================================
# Generador principal
# =============================================================================

def generate_dataset(
    total_records: int = 500_000,
    batch_size: int = 5_000,
    output_file: str = "orders.json",
    seed: int = 42
) -> Path:
    """
    Genera el dataset completo en lotes para evitar saturar la RAM.
    Escribe en formato JSON Lines (1 documento por línea) para carga eficiente.
    """
    random.seed(seed)
    fake = Faker(["es_MX", "en_US", "pt_BR"])
    Faker.seed(seed)

    output_path = Path(output_file)
    total_batches = (total_records + batch_size - 1) // batch_size

    print(f"\n{'='*60}")
    print(f"  Generador Sintético — IT2iD Benchmark")
    print(f"{'='*60}")
    print(f"  Registros totales : {total_records:,}")
    print(f"  Tamaño de lote    : {batch_size:,}")
    print(f"  Lotes             : {total_batches:,}")
    print(f"  Salida            : {output_path.absolute()}")
    print(f"  Semilla aleatoria : {seed}")
    print(f"{'='*60}\n")

    generated = 0
    with open(output_path, "w", encoding="utf-8") as f:
        with tqdm(total=total_records, unit="docs", desc="Generando", ncols=70) as pbar:
            while generated < total_records:
                batch_count = min(batch_size, total_records - generated)
                batch = [generate_order(fake) for _ in range(batch_count)]
                for doc in batch:
                    f.write(json.dumps(doc, ensure_ascii=False) + "\n")
                generated += batch_count
                pbar.update(batch_count)

    file_size_mb = output_path.stat().st_size / (1024 * 1024)
    print(f"\n[OK] Dataset generado: {generated:,} registros ({file_size_mb:.1f} MB)")
    print(f"   Archivo: {output_path.absolute()}\n")
    return output_path


# =============================================================================
# CLI
# =============================================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Generador de dataset sintético para benchmark IT2iD"
    )
    parser.add_argument("--records",    type=int, default=500_000, help="Total de documentos a generar (default: 500000)")
    parser.add_argument("--batch-size", type=int, default=5_000,   help="Documentos por lote (default: 5000)")
    parser.add_argument("--output",     type=str, default="orders.json", help="Archivo de salida (default: orders.json)")
    parser.add_argument("--seed",       type=int, default=42,       help="Semilla aleatoria (default: 42)")
    args = parser.parse_args()

    generate_dataset(
        total_records=args.records,
        batch_size=args.batch_size,
        output_file=args.output,
        seed=args.seed
    )

