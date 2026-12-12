package app.gravitre.securestore

import android.app.Activity
import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import app.tauri.annotation.Command
import app.tauri.annotation.InvokeArg
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

@InvokeArg
class KeyArgs {
    lateinit var service: String
    lateinit var name: String
}

@InvokeArg
class EntryArgs {
    lateinit var service: String
    lateinit var name: String
    lateinit var value: String
}

/**
 * The phone app's session and sign-in verifier, encrypted with AES-256-GCM under a key generated in
 * Android Keystore (not exportable). Ciphertext is kept in app-private preferences, one file per app
 * identity, and bound to its identity and name as associated data.
 *
 * The app's Rust code checks the identity and name before calling; this class only refuses blanks.
 * Values are never logged.
 */
@TauriPlugin
class SecureStorePlugin(private val activity: Activity) : Plugin(activity) {
    private companion object {
        const val KEYSTORE = "AndroidKeyStore"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val TAG_BITS = 128
        const val SAFE = "^[A-Za-z0-9._-]+$"
    }

    private fun checked(service: String, name: String) {
        require(service.matches(Regex(SAFE)) && name.matches(Regex(SAFE))) { "invalid secret key" }
    }

    private fun prefs(service: String): SharedPreferences =
        activity.applicationContext.getSharedPreferences("gravitre_secure_$service", Context.MODE_PRIVATE)

    private fun keyAlias(service: String) = "gravitre.secure.$service"

    private fun key(service: String): SecretKey {
        val store = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (store.getKey(keyAlias(service), null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE)
        generator.init(
            KeyGenParameterSpec.Builder(
                keyAlias(service),
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }

    private fun aad(service: String, name: String) = "$service/$name".toByteArray(Charsets.UTF_8)

    @Command
    fun get(invoke: Invoke) {
        try {
            val args = invoke.parseArgs(KeyArgs::class.java)
            checked(args.service, args.name)
            val prefs = prefs(args.service)
            val stored = prefs.getString(args.name, null)
            val ret = JSObject()
            if (stored == null) {
                ret.put("value", null)
                invoke.resolve(ret)
                return
            }
            val value = try {
                val parts = stored.split(":", limit = 2)
                require(parts.size == 2) { "malformed entry" }
                val iv = Base64.decode(parts[0], Base64.NO_WRAP)
                val sealed = Base64.decode(parts[1], Base64.NO_WRAP)
                val cipher = Cipher.getInstance(TRANSFORMATION)
                cipher.init(Cipher.DECRYPT_MODE, key(args.service), GCMParameterSpec(TAG_BITS, iv))
                cipher.updateAAD(aad(args.service, args.name))
                String(cipher.doFinal(sealed), Charsets.UTF_8)
            } catch (e: Exception) {
                // Can't be opened here (key gone, restored from another device, tampered): remove it
                // and read as absent, so the app shows the user as signed out rather than failing open.
                prefs.edit().remove(args.name).commit()
                null
            }
            ret.put("value", value)
            invoke.resolve(ret)
        } catch (e: Exception) {
            invoke.reject("secure storage read failed")
        }
    }

    @Command
    fun set(invoke: Invoke) {
        try {
            val args = invoke.parseArgs(EntryArgs::class.java)
            checked(args.service, args.name)
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.ENCRYPT_MODE, key(args.service))
            cipher.updateAAD(aad(args.service, args.name))
            val sealed = cipher.doFinal(args.value.toByteArray(Charsets.UTF_8))
            val entry = Base64.encodeToString(cipher.iv, Base64.NO_WRAP) + ":" +
                Base64.encodeToString(sealed, Base64.NO_WRAP)
            if (!prefs(args.service).edit().putString(args.name, entry).commit()) {
                invoke.reject("secure storage write failed")
                return
            }
            invoke.resolve()
        } catch (e: Exception) {
            invoke.reject("secure storage write failed")
        }
    }

    @Command
    fun delete(invoke: Invoke) {
        try {
            val args = invoke.parseArgs(KeyArgs::class.java)
            checked(args.service, args.name)
            if (!prefs(args.service).edit().remove(args.name).commit()) {
                invoke.reject("secure storage delete failed")
                return
            }
            invoke.resolve()
        } catch (e: Exception) {
            invoke.reject("secure storage delete failed")
        }
    }
}
