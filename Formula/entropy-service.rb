class EntropyService < Formula
  desc "Self-hosted random data server and analysis client"
  homepage "https://github.com/fantuz/entropy-service"
  version "2.13.0"
  license "MIT"

  depends_on "gtk4"
  depends_on :macos
  depends_on "pygobject3"

  on_arm do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.13.0/entropy-service_2.13.0_darwin_arm64.tar.gz"
    sha256 "bdcb60f6c0d9b0be56194ce90fd04ad56609806782716d9cb053d2702ff91062"
  end

  on_intel do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.13.0/entropy-service_2.13.0_darwin_amd64.tar.gz"
    sha256 "e3a06b93b4ce75ae3a36c1531217bfb03b068fd16ed118ab84b4d422dffcc5f3"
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
    # Importing GTK can initialize the macOS display. CI exercises the
    # installed GUI from a desktop session after this sandboxed CLI test.
    assert_predicate libexec/"entropy-gui-macos", :executable?
    assert_predicate libexec/"entropy_gui/app.py", :file?
    %w[server client].each do |role|
      utility = bin/"entropy-#{role}"
      assert_equal role, JSON.parse(shell_output("#{utility} -describe-json")).fetch("role")
      assert_predicate bin/"entropy-#{role}-gui", :executable?
    end
  end
end
