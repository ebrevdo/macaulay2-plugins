lazy = x -> (
    needsPackage "Lib";
    (value getGlobalSymbol "libF") x)
