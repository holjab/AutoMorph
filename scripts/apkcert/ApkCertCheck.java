import com.android.apksig.ApkVerifier;

import java.io.File;
import java.security.MessageDigest;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;

/**
 * Verifies the signature of each APK given on the command line and prints one
 * tab-separated line per file:
 *   OK    path  sha256-of-signer-cert[,sha256...]
 *   FAIL  path  reason
 * Uses apksig, which is bundled in the Morphe Desktop JAR.
 */
public final class ApkCertCheck {
    public static void main(String[] args) {
        if (args.length == 0) {
            System.err.println("usage: ApkCertCheck <apk>...");
            System.exit(2);
        }
        for (String path : args) {
            System.out.println(check(path));
        }
    }

    private static String check(String path) {
        try {
            ApkVerifier.Result result = new ApkVerifier.Builder(new File(path)).build().verify();
            if (!result.isVerified()) {
                String reason = result.getAllErrors().isEmpty()
                        ? "signature not verified"
                        : result.getAllErrors().get(0).toString();
                return "FAIL\t" + path + "\t" + oneLine(reason);
            }
            List<String> digests = new ArrayList<>();
            MessageDigest sha256 = MessageDigest.getInstance("SHA-256");
            for (X509Certificate cert : result.getSignerCertificates()) {
                digests.add(HexFormat.of().formatHex(sha256.digest(cert.getEncoded())));
            }
            if (digests.isEmpty()) {
                return "FAIL\t" + path + "\tno signer certificate";
            }
            return "OK\t" + path + "\t" + String.join(",", digests);
        } catch (Exception e) {
            return "FAIL\t" + path + "\t" + oneLine(e.getClass().getSimpleName() + ": " + e.getMessage());
        }
    }

    private static String oneLine(String s) {
        return s == null ? "" : s.replaceAll("[\\t\\r\\n]+", " ");
    }
}
