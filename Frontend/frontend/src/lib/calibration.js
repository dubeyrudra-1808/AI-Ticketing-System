// Rounds down, so 79.6% never reads as having reached a target of 80%. The small part undoes 0.29 * 100 = 28.999…
export const percent = (share) => `${Math.floor(share * 100 + 1e-6)}%`

// Same formula as app/services/calibration.py: lower bound of the 95% Wilson interval.
function wilsonLow(k, n) {
  if (n === 0) return 0
  const z = 1.96
  const p = k / n
  const centre = p + (z * z) / (2 * n)
  const margin = z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))
  return (centre - margin) / (1 + (z * z) / n)
}

/** Fewest further reviews that could clear the target, if people agree with the AI in every one of them. */
export function reviewsNeeded({ n, agreed }, { target, min_band_samples: minimum }) {
  let more = Math.max(0, minimum - n)
  // The limit only matters for a target of 100%, which no number of reviews can prove.
  while (wilsonLow(agreed + more, n + more) < target && more < 10_000) more++
  return more
}

/** What the evidence says today about the confidence this ticket was triaged with. */
export function explainBand(stats, { model, confidence }) {
  const bands = stats.models.find((m) => m.model === model)?.bands ?? []
  const band = bands.find((b) => confidence >= b.lo && confidence < b.hi) ?? bands.at(-1)
  if (!band || band.n < stats.min_band_samples) {
    return `Not enough reviewed tickets at this confidence yet (${band?.n ?? 0} of ${stats.min_band_samples}).`
  }
  const fact = `This model is right ${percent(band.rate)} of the time at this confidence; your target is ${percent(stats.target)}.`
  if (band.trusted || band.rate < stats.target) return fact
  if (band.wilson_low < stats.target) {
    return `${fact} With only ${band.n} reviews the true figure could be as low as ${percent(band.wilson_low)}, so it is not proven yet.`
  }
  return `${fact} A higher confidence band is not proven yet, so this one waits.`
}
