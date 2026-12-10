"""Format d'exposition Prometheus (texte), sans dépendance externe.

Les métriques sont calculées depuis la base : elles restent justes quel que
soit le nombre de processus web et de workers (contrairement aux compteurs
en mémoire, propres à chaque processus).
"""

from dataclasses import dataclass, field


@dataclass
class Metric:
    """Une métrique et ses échantillons.

    Attributes:
        name: Nom Prometheus (``snake_case``).
        kind: ``gauge`` ou ``counter``.
        help: Description.
        samples: Liste de ``(labels, valeur)``.
    """

    name: str
    kind: str
    help: str
    samples: list[tuple[dict[str, str], float]] = field(default_factory=list)

    def add(self, value: float, **labels: str) -> "Metric":
        """Ajoute un échantillon.

        Args:
            value: Valeur numérique.
            **labels: Étiquettes de l'échantillon.

        Returns:
            La métrique (chaînage).
        """
        self.samples.append((labels, float(value)))
        return self


def _escape(value: str) -> str:
    """Échappe une valeur d'étiquette selon le format Prometheus.

    Args:
        value: Valeur brute.

    Returns:
        La valeur échappée.
    """
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def render(metrics: list[Metric]) -> str:
    """Sérialise des métriques au format texte Prometheus 0.0.4.

    Args:
        metrics: Métriques à exposer.

    Returns:
        Le corps de la réponse ``/metrics``.
    """
    lines: list[str] = []
    for metric in metrics:
        lines.append(f"# HELP {metric.name} {metric.help}")
        lines.append(f"# TYPE {metric.name} {metric.kind}")
        for labels, value in metric.samples:
            label_str = ",".join(f'{key}="{_escape(val)}"' for key, val in sorted(labels.items()))
            suffix = f"{{{label_str}}}" if label_str else ""
            number = int(value) if value.is_integer() else round(value, 6)
            lines.append(f"{metric.name}{suffix} {number}")
    return "\n".join(lines) + "\n"


def quantile(values: list[float], q: float) -> float:
    """Quantile par la méthode du rang le plus proche.

    Args:
        values: Valeurs.
        q: Quantile entre 0 et 1.

    Returns:
        La valeur au quantile, 0 si la liste est vide.
    """
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(q * len(ordered)) - 1))
    return float(ordered[index])
