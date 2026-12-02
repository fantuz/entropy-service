class EntropyService < Formula
  desc "Self-hosted random data server and analysis client"
  homepage "https://github.com/fantuz/entropy-service"
  version "2.9.5"
  license "MIT"

  depends_on "gtk4"
  depends_on :macos
  depends_on "pygobject3"

  on_arm do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.9.5/entropy-service_2.9.5_darwin_arm64.tar.gz"
    sha256 "4943dcdff275fd4d9b4d81ad9b9a78ea6a64c22d88e3aa4896801f81d9f017a8"
  end

  on_intel do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.9.5/entropy-service_2.9.5_darwin_amd64.tar.gz"
    sha256 "4d63412bdb1fb79dc9b28ff097435f703c3ce98390f89a2d60e0d464a438a40f"
  end

  def install
    libexec.install "entropy-gui", "entropy-gui-macos", "entropy_gui"
    %w[server client].each do |role|
      utility = "entropy-#{role}"
      libexec.install utility
      bin.install_symlink libexec/utility
      (bin/"#{utility}-gui").write <<~SH
        #!/bin/sh
        export PYTHONDONTWRITEBYTECODE=1
        export PATH="#{HOMEBREW_PREFIX}/bin:$PATH"
        exec "#{opt_libexec}/entropy-gui-macos" --view #{role} "$@"
      SH
      (bin/"#{utility}-gui").chmod 0755
    end
    doc.install "docs/macos.md", "docs/desktop-gui.md", "WORDLIST_NOTICES.txt", "QUANTIS_NOTICES.txt"
  end

  test do
    system libexec/"entropy-gui-macos", "--python-check", "-B", "-c",
           "import sys, gi; gi.require_foreign('cairo'); sys.path.insert(0, sys.argv[1]); import entropy_gui.app", libexec
    ENV["COLUMNS"] = "255"
    %w[server client].each do |role|
      utility = bin/"entropy-#{role}"
      assert_equal role, JSON.parse(shell_output("#{utility} -describe-json")).fetch("role")
      help = shell_output("#{utility}-gui --help")
      assert_match "#{libexec}/entropy-#{role}", help
    end
  end
end
