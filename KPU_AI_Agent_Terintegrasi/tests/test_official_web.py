import unittest
from types import SimpleNamespace as NS

from app.agent.official_web import extract_web_citations, is_official_web_url


class OfficialWebTest(unittest.TestCase):
    def test_domains(self):
        self.assertTrue(is_official_web_url("https://kab-subang.kpu.go.id/a"))
        self.assertTrue(is_official_web_url("https://jdih.kpu.go.id/a"))
        self.assertTrue(is_official_web_url("https://www.kpu.go.id/a"))
        self.assertTrue(is_official_web_url("https://subang.go.id/a"))
        self.assertFalse(is_official_web_url("https://kab-tanahdatar.kpu.go.id/a"))
        self.assertFalse(is_official_web_url("https://kpu.go.id.evil.com/a"))
        self.assertFalse(is_official_web_url("http://kpu.go.id/a"))
        self.assertFalse(is_official_web_url("https://user:pw@kpu.go.id/a"))

    def test_only_approved_citations(self):
        anns = [
            NS(type="url_citation", url="https://jdih.kpu.go.id/abc", title="JDIH"),
            NS(type="url_citation", url="https://evil.example/abc", title="Evil"),
        ]
        response = NS(output=[NS(type="message", content=[NS(annotations=anns)])])
        sources = extract_web_citations(response)
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0].url, "https://jdih.kpu.go.id/abc")


if __name__ == "__main__":
    unittest.main()


def test_jabarprov_no_longer_used_after_kpu_only_scope():
    from app.agent.official_web import is_official_web_url
    assert not is_official_web_url("https://jabarprov.go.id/berita/pilkades-digital")
    assert is_official_web_url("https://www.kpu.go.id/berita")


def test_official_social_posts_are_citable_but_other_accounts_are_not():
    from app.agent.official_services import official_social_account
    from app.agent.official_web import _search_domains, extract_web_citations

    ok = ["https://x.com/KPU_ID/status/1", "https://twitter.com/kpu_id/status/2", "https://www.tiktok.com/@kpu_ri/video/3",
          "https://www.facebook.com/kpu.subang/posts/4", "https://m.facebook.com/KPURepublikIndonesia/videos/5",
          "https://www.instagram.com/kpu_ri/p/abc/", "https://www.instagram.com/kpu.subang/reel/xyz/", "https://www.youtube.com/channel/UC8ehTkYJySWBEWYMulpBu9w/videos"]
    bad = ["https://x.com/kpu_palsu/status/1", "https://www.instagram.com/kpu_subang/p/abc/", "https://www.instagram.com/p/abc/", "https://www.youtube.com/watch?v=x",
           "https://www.tiktok.com/@kpu_ri_official/video/3", "http://x.com/KPU_ID/status/1",
           "https://facebook.com.evil.test/kpu.subang/posts/1", "https://www.facebook.com/story.php?id=1"]
    assert all(official_social_account(u) for u in ok)
    assert not any(official_social_account(u) for u in bad)
    assert "x.com" in _search_domains() and "jdih.kpu.go.id" in _search_domains()

    def ann(url, title):
        return NS(type="url_citation", url=url, title=title)
    response = NS(output=[NS(type="message", content=[NS(annotations=[
        ann("https://x.com/KPU_ID/status/9", "Pengumuman rekrutmen"), ann("https://x.com/akun_lain/status/9", "palsu"),
        ann("https://www.kpu.go.id/berita/baca/1", "Berita KPU")])])])
    sources = extract_web_citations(response)
    assert [(s.kind, s.url) for s in sources] == [("medsos", "https://x.com/KPU_ID/status/9"), ("web", "https://www.kpu.go.id/berita/baca/1")]
    assert sources[0].title.startswith("X (Twitter) KPU RI")
