import CryptoKit
import Foundation
import Security

/// Creates the API token on the phone. Only its SHA-256 hash goes into the
/// server configuration, so the token never leaves the device in clear text.
enum ServerSetup {
    static let pendingTokenKey = "pending_api_token"

    static func newToken() -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        _ = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        let b64 = Data(bytes).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
        return "cb_" + b64
    }

    static func sha256Hex(_ s: String) -> String {
        SHA256.hash(data: Data(s.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// Server address for a plain IPv4 address, using sslip.io for automatic HTTPS.
    static func sslipHost(for ip: String) -> String? {
        let parts = ip.trimmingCharacters(in: .whitespaces).split(separator: ".")
        guard parts.count == 4, parts.allSatisfy({ Int($0).map { (0...255).contains($0) } ?? false }) else {
            return nil
        }
        return "https://" + parts.joined(separator: "-") + ".sslip.io"
    }

    static func cloudInit(tokenHash: String, githubToken: String, repo: String) -> String {
        template
            .replacingOccurrences(of: "###TOKEN_HASH###", with: tokenHash)
            .replacingOccurrences(of: "###GITHUB_READONLY_TOKEN###", with: githubToken)
            .replacingOccurrences(of: "###GITHUB_REPO###", with: repo)
    }

    // Keep in sync with deploy/cloud-init.yaml
    static let template = """
    #cloud-config
    # CloudBridge server setup (Ubuntu 24.04)
    package_update: true
    packages: [docker.io, docker-compose-v2, git, ufw, unattended-upgrades]

    write_files:
      - path: /root/cb-setup.sh
        permissions: "0700"
        content: |
          #!/bin/bash
          set -euo pipefail
          TOKEN_HASH="###TOKEN_HASH###"
          GH_TOKEN="###GITHUB_READONLY_TOKEN###"
          GH_REPO="###GITHUB_REPO###"
          IP=$(curl -fsS https://api.ipify.org || hostname -I | awk '{print $1}')
          DOMAIN="$(echo "$IP" | tr . -).sslip.io"
          ufw default deny incoming
          ufw allow 22/tcp && ufw allow 80/tcp && ufw allow 443/tcp
          ufw --force enable
          # Token only for a private repository; public ones are cloned without it.
          if [ -n "${GH_TOKEN}" ]; then SRC="https://x-access-token:${GH_TOKEN}@github.com/${GH_REPO}.git"; else SRC="https://github.com/${GH_REPO}.git"; fi
          git clone --depth 1 "${SRC}" /opt/cloudbridge
          git -C /opt/cloudbridge remote set-url origin "https://github.com/${GH_REPO}.git"
          cd /opt/cloudbridge/backend
          cp .env.example .env
          sed -i "s/^CB_DOMAIN=.*/CB_DOMAIN=${DOMAIN}/" .env
          docker compose build
          docker compose run --rm api set-token-hash "${TOKEN_HASH}"
          docker compose up -d
          echo "CloudBridge bereit: https://${DOMAIN}" > /root/cloudbridge.txt
          rm -f /root/cb-setup.sh

    runcmd:
      - [bash, /root/cb-setup.sh]
    """
}
