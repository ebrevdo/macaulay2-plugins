newPackage("UsesLib", PackageImports => {"Lib"})
export {"useIt"}
useIt = n -> libF n
-- libG in a comment is not a use
s = "libG in a string is not a use"
beginDocumentation()
TEST ///
  assert(useIt 1 == 2)
///
end
libG 3
