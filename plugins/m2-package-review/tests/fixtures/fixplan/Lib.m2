newPackage("Lib", Version => "0.1")
export {"libF", "libG"}
exportMutable {"libPath"}
libPath = ""
libF = method()
libF ZZ := n -> n + 1
libF List := L -> apply(L, libF)
libG = x -> libF x
beginDocumentation()
doc ///
  Key
    libF
    (libF, ZZ)
  Headline
    adds one
///
TEST ///
  assert(libF 1 == 2)
///
TEST ///
  assert(libG 1 == 2)
///
