class EntropyService < Formula
  desc "Self-hosted random data server and analysis client"
  homepage "https://github.com/fantuz/entropy-service"
  version "2.10.1"
  license "MIT"

  depends_on "gtk4"
  depends_on :macos
  depends_on "pygobject3"

  on_arm do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.10.1/entropy-service_2.10.1_darwin_arm64.tar.gz"
    sha256 "edb5c45ba28ff01feef5ae412601ad0dbec569d91cb37fe85d13d72280da36c8"
  end

  on_intel do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.10.1/entropy-service_2.10.1_darwin_amd64.tar.gz"
    sha256 "1c77b4ac3726f8ddf58093f207aa773de7748bb47b6309272b6647d2d2345cab"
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
