package es.cmos486.wiboxcall

import org.junit.Assert.assertEquals
import org.junit.Test

class QuickOptionTest {
    private fun pkg(buttons: String) = """{"doorbell":"d1","name":"Portal","buttons":[$buttons]}""".toByteArray()

    @Test fun messageOptionsAreKnownAndUpToFourAreKept() {
        val config = CameraConfig.fromPackageJson(pkg(
            """{"id":1,"label":"Abrir","icon":"door","hold":true,"msg":false,"door":false},
               {"id":2,"label":"Ahora bajo","icon":"bell","hold":false,"msg":true,"door":false},
               {"id":3,"label":"Le abro","icon":"door","hold":true,"msg":true,"door":true},
               {"id":4,"label":"Buzon","icon":"bell","hold":false,"msg":true},
               {"id":5,"label":"Extra","icon":"bell","hold":false}"""))
        assertEquals(listOf(1, 2, 3, 4), config.quick.map { it.id })
        assertEquals(listOf(false, true, true, true), config.quick.map { it.message })
        assertEquals(listOf(false, false, true, false), config.quick.map { it.door })
    }

    @Test fun theFixedOpenDoorButtonFollowsThePackage() {
        assertEquals(true, CameraConfig.fromPackageJson("""{"doorbell":"d1","name":"P","openDoor":true}""".toByteArray()).openDoor)
        assertEquals(false, CameraConfig.fromPackageJson("""{"doorbell":"d1","name":"P"}""".toByteArray()).openDoor)  // older integration
    }

    @Test fun anOlderIntegrationSendsNoKindAndNothingIsAMessage() {
        val config = CameraConfig.fromPackageJson(pkg("""{"id":1,"label":"Open door","icon":"door","hold":true}"""))
        assertEquals(false, config.quick.single().message)
    }
}
