from prometheus_client import Counter

BUSINESS_OPERATIONS = Counter(
    "inventory_business_operations", "Committed business operations", ["operation"]
)
