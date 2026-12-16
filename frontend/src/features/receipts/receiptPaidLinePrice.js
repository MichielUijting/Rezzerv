// Display only the reconciled gross + signed discount convention.
export function signedReceiptLinePrice(line, { gross, quantity, reconciled }) {
  if (!reconciled || line?.line_role !== 'product' || !Number(line?.inventory_eligible) ||
      gross === null || gross === undefined || gross === '' ||
      quantity === null || quantity === undefined || quantity === '') return null
  const g = Number(gross)
  const q = Number(quantity)
  const discount = Number(line.discount_amount)
  if (![g, q, discount].every(Number.isFinite) || g < 0 || q <= 0 ||
      discount >= 0 || g + discount < 0) return null
  const amount = Math.round((g + discount) * 100) / 100
  return { amount, unitPrice: amount / q }
}
