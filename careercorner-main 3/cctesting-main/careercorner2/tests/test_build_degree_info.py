"""The degree-page collectors, tested on small saved pages (no network)."""
import sys
from pathlib import Path

import pytest

pytest.importorskip("bs4")
pytest.importorskip("requests")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_degree_info as b  # noqa: E402

LONG = "Texto do curso. " * 30


def test_uporto_page_keeps_description_and_outlets_and_reads_the_school():
    html = ("<html><body><nav>menu</nav><h3>Licenciatura em Biologia</h3><p>" + LONG + "</p>"
            "<h4>Saídas Profissionais</h4><p>Investigação e Ensino</p><h4>Onde</h4><p>Faculdade de Ciências</p>"
            "<h4>Tipo de Curso</h4><p>Licenciatura</p></body></html>")
    r = b.parse_uporto_page(html, "https://www.up.pt/x/")
    assert r["title"] == "Biologia" and r["school"] == "Faculdade de Ciências"
    assert r["text"].startswith("Objetivos\n") and "Saídas Profissionais" in r["text"]
    assert "Tipo de Curso" not in r["text"]


def test_uporto_page_without_a_description_is_skipped():
    html = "<html><body><h3>Licenciatura em Economia</h3><h4>Onde</h4><p>FEP</p></body></html>"
    assert b.parse_uporto_page(html, "https://www.up.pt/x/") is None


def test_nova_fct_page_drops_the_admissions_box():
    html = ("<html><body><h2>Licenciatura em Química</h2><p>Frase de abertura.</p>"
            "<p>Candidaturas 2026/27</p><p>Vagas:</p><p>30</p><p>Coordenador do curso:</p><p>Ana Silva</p>"
            "<p>ana@fct.unl.pt</p><h4>Porquê esta licenciatura?</h4><p>Boa formação.</p><h5>Ingresso</h5></body></html>")
    r = b.parse_nova_page(html, "https://www.fct.unl.pt/ensino/curso/licenciatura-em-quimica")
    assert r["title"] == "Química"
    assert "Vagas" not in r["text"] and "ana@fct.unl.pt" not in r["text"]
    assert "Frase de abertura." in r["text"] and "Boa formação." in r["text"]


def test_ulisboa_page_starts_at_objectives_or_outlets_and_stops_before_the_detail_link():
    with_objectives = ("<html><body><h1>Design | ULisboa</h1><p>Passar para o conteúdo principal</p><p>Design</p><p>Faculdade de Arquitetura</p><p>Ajuda</p>"
                       "<h3>Objetivos</h3><p>Formar designers.</p><h3>Saídas Profissionais</h3><p>Equipas.</p>"
                       "<a>Página de detalhe</a><p>Concurso nacional de acesso</p></body></html>")
    r = b.parse_ulisboa_page(with_objectives, "https://www.ulisboa.pt/curso/licenciatura/design")
    assert r["title"] == "Design" and r["school"] == "Faculdade de Arquitetura"
    assert r["text"] == "Objetivos\nFormar designers.\nSaídas Profissionais\nEquipas."
    only_outlets = ("<html><body><p>Arquitetura | ULisboa</p><p>Passar para o conteúdo principal</p><p>Arquitetura</p><p>Instituto Superior Técnico</p>"
                    "<h3>Saídas Profissionais</h3><p>Arquitetos.</p><p>Concurso nacional de acesso</p></body></html>")
    r2 = b.parse_ulisboa_page(only_outlets, "https://www.ulisboa.pt/curso/mestrado-integrado/arquitetura-0")
    assert r2["text"] == "Saídas Profissionais\nArquitetos."


def test_squash_ignores_spacing_and_a_question_mark():
    assert b.squash("Porquê esta licenciatura?\n Boa") == b.squash("porquê  esta licenciatura Boa")
