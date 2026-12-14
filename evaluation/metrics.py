from collections import Counter, defaultdict


def prf(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    if precision is None or recall is None:
        f1 = None
    elif precision + recall == 0:
        f1 = 0.0
    else:
        f1 = 2 * precision * recall / (precision + recall)
    return {"precision": precision, "recall": recall, "f1": f1}


def classification_report(pairs, labels):
    counts = Counter(pairs)
    matrix = {gold: {pred: counts.get((gold, pred), 0) for pred in labels} for gold in labels}
    total = sum(counts.values())
    correct = sum(matrix[label][label] for label in labels)

    per_class = {}
    for label in labels:
        tp = matrix[label][label]
        fp = sum(matrix[other][label] for other in labels if other != label)
        fn = sum(matrix[label][other] for other in labels if other != label)
        per_class[label] = {**prf(tp, fp, fn), "support": tp + fn, "predicted": tp + fp}

    scored = [m for label, m in per_class.items() if m["support"] > 0 and m["f1"] is not None]
    macro_f1 = sum(m["f1"] for m in scored) / len(scored) if scored else None
    return {
        "total": total,
        "accuracy": correct / total if total else None,
        "labels": list(labels),
        "confusion_matrix": matrix,
        "per_class": per_class,
        "macro_f1": macro_f1,
    }


def per_category_accuracy(rows):
    seen = defaultdict(lambda: [0, 0])
    for row in rows:
        for category in row["categories"]:
            seen[category][0] += 1
            seen[category][1] += row["expected"] == row["predicted"]
    return {
        category: {"claims": total, "correct": correct, "accuracy": correct / total}
        for category, (total, correct) in sorted(seen.items())
    }


def render_confusion(report):
    labels = report["labels"]
    width = max(len(label) for label in labels) + 2
    header = " " * width + "".join(f"{label:>{width}}" for label in labels)
    lines = ["gold \\ predicted", header]
    for gold in labels:
        lines.append(f"{gold:<{width}}" + "".join(f"{report['confusion_matrix'][gold][pred]:>{width}}" for pred in labels))
    return "\n".join(lines)


def lower_bound_when_all_correct(total, alpha=0.05):
    if total <= 0:
        return None
    return (alpha / 2) ** (1 / total)
