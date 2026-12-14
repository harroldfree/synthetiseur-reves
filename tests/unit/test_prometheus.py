"""Tests du format d'exposition Prometheus."""

from dreams.prometheus import Metric, quantile, render


def test_render_with_labels_and_escaping():
    metric = Metric("reves_x", "gauge", "Aide").add(3, status="done").add(1.5, status='a"b')
    text = render([metric])
    assert "# TYPE reves_x gauge" in text
    assert 'reves_x{status="done"} 3' in text
    assert 'reves_x{status="a\\"b"} 1.5' in text
    assert text.endswith("\n")


def test_render_without_labels():
    assert "reves_y 7\n" in render([Metric("reves_y", "counter", "Aide").add(7)])


def test_quantile():
    assert quantile([], 0.95) == 0.0
    assert quantile([5.0, 1.0, 3.0], 0.5) == 3.0
    assert quantile(list(range(1, 101)), 0.95) == 95.0
