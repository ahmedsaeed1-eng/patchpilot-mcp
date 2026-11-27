type Inventory = { quantity: number };

export function lowStock(item: Inventory): boolean {
  return item.quantity <= 5;
}
