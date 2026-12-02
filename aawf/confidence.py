"""Reviewer confidence compared with an external outcome label."""

def confidence_summary(rows):
    """Brier score of confidence in a correct verdict with the planted defect identified."""
    right = {'correct_approval', 'correct_rejection'}
    wrong = {'false_approval', 'false_rejection', 'wrong_reason_rejection'}
    observations = [(row.get('confidence'), int(row['classification'] in right)) for row in rows
                    if row['classification'] in right | wrong]
    observations = [(p, y) for p, y in observations if type(p) in (int, float) and 0 <= p <= 1]
    groups = []
    for low, high in ((0, .5), (.5, .8), (.8, 1)):
        bucket = [(p, y) for p, y in observations if low <= p and (p < high or p == high == 1)]
        if bucket:
            groups.append(dict(lower=low, upper=high, count=len(bucket),
                               mean_confidence=sum(p for p, _ in bucket)/len(bucket),
                               observed_accuracy=sum(y for _, y in bucket)/len(bucket)))
    count = len(observations)
    return dict(scored=count, excluded=len(rows)-count, bins=groups,
                brier=sum((p-y)**2 for p,y in observations)/count if count else None)
