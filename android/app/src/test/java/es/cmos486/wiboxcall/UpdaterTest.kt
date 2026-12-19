package es.cmos486.wiboxcall

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class UpdaterTest {
    @Test fun readsVersionsFromTags() {
        assertEquals("0.2.0", Updater.versionOf("v0.2.0"))
        assertEquals("1.10.3", Updater.versionOf("android-v1.10.3"))
        assertEquals("2", Updater.versionOf("2"))
        assertNull(Updater.versionOf("nightly"))
    }

    @Test fun comparesNumbersNotText() {
        assertTrue(Updater.isNewer("0.2.0", "0.1.0"))
        assertTrue(Updater.isNewer("0.10.0", "0.9.0"))  // not "0.10" < "0.9"
        assertTrue(Updater.isNewer("1.0", "0.9.9"))
        assertFalse(Updater.isNewer("0.1.0", "0.1.0"))
        assertFalse(Updater.isNewer("0.1", "0.1.0"))
        assertFalse(Updater.isNewer("0.0.9", "0.1.0"))
    }

    private val release = """
        {"tag_name":"v0.2.0","body":"Faster pairing.\n\nFixes the lock screen.","html_url":"https://github.com/cmos486/wibox-intercom-call/releases/tag/v0.2.0",
         "assets":[{"name":"notes.txt","browser_download_url":"https://github.com/cmos486/wibox-intercom-call/releases/download/v0.2.0/notes.txt"},
                   {"name":"wiboxcall-0.2.0.apk","browser_download_url":"https://github.com/cmos486/wibox-intercom-call/releases/download/v0.2.0/wiboxcall-0.2.0.apk"}]}
    """

    @Test fun parsesTheLatestRelease() {
        val r = Updater.parse(release)!!
        assertEquals("0.2.0", r.version)
        assertEquals("https://github.com/cmos486/wibox-intercom-call/releases/download/v0.2.0/wiboxcall-0.2.0.apk", r.apkUrl)
        assertTrue(r.notes.startsWith("Faster pairing."))
    }

    @Test fun onlyDownloadsFromTheProjectsOwnReleases() {
        val elsewhere = release.replace("https://github.com/cmos486/wibox-intercom-call/releases/download/v0.2.0/wiboxcall-0.2.0.apk", "https://example.com/evil.apk")
        assertNull(Updater.parse(elsewhere)!!.apkUrl)
    }

    @Test fun aReleaseWithoutAnApkStillParses() {
        val r = Updater.parse("""{"tag_name":"v0.3.0","body":"","html_url":"https://github.com/cmos486/wibox-intercom-call/releases/tag/v0.3.0","assets":[]}""")!!
        assertNull(r.apkUrl)
        assertEquals("0.3.0", r.version)
    }

    @Test fun aTagWithoutANumberIsNoRelease() {
        assertNull(Updater.parse("""{"tag_name":"nightly"}"""))
    }

    @Test fun picksTheNewestPublishedReleaseIncludingPreReleases() {
        val base = "https://github.com/cmos486/wibox-intercom-call/releases"
        val json = """[
            {"tag_name":"v0.3.0","draft":true,"body":"","html_url":"$base/tag/v0.3.0","assets":[]},
            {"tag_name":"v0.2.0","draft":false,"prerelease":true,"body":"b","html_url":"$base/tag/v0.2.0",
             "assets":[{"name":"wiboxcall-0.2.0.apk","browser_download_url":"$base/download/v0.2.0/wiboxcall-0.2.0.apk"}]},
            {"tag_name":"v0.1.0","draft":false,"prerelease":true,"body":"","html_url":"$base/tag/v0.1.0","assets":[]}
        ]"""
        val r = Updater.parseList(json)!!
        assertEquals("0.2.0", r.version)
        assertEquals("$base/download/v0.2.0/wiboxcall-0.2.0.apk", r.apkUrl)
        assertNull(Updater.parseList("[]"))
    }

    @Test fun aNormalReleaseAfterPreReleasesIsPicked() {
        // From v0.2.0 releases are normal ("Latest"); the list holds both kinds.
        val base = "https://github.com/cmos486/wibox-intercom-call/releases"
        val json = """[
            {"tag_name":"v0.2.0","draft":false,"prerelease":false,"body":"stable","html_url":"$base/tag/v0.2.0",
             "assets":[{"name":"wiboxcall-0.2.0.apk","browser_download_url":"$base/download/v0.2.0/wiboxcall-0.2.0.apk"}]},
            {"tag_name":"v0.1.8","draft":false,"prerelease":true,"body":"","html_url":"$base/tag/v0.1.8","assets":[]}
        ]"""
        val r = Updater.parseList(json)!!
        assertEquals("0.2.0", r.version)
        assertEquals("$base/download/v0.2.0/wiboxcall-0.2.0.apk", r.apkUrl)
        assertTrue(Updater.isNewer(r.version, "0.1.8"))
    }
}
