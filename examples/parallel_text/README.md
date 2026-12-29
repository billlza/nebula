# Count a UTF-8 file on two threads

From the repository root, build and run the CLI with the bundled standard library.

```sh
build/nebula build examples/parallel_text/count.nb --mode release -o build/count
printf 'one two\nthree' > build/sample.txt
build/count build/sample.txt
```

The program prints `{"lines":2,"words":3,"bytes":13}`. It exits with status 2
for incorrect arguments and 1 for a read or UTF-8 error.

The parent reads the whole file once. One scoped worker writes the line
count to a separate integer while the other returns the word count. They
borrow the same string read-only until the join. This example uses two
linear scans and a native thread per invocation. For many small files,
compare with a single-threaded loop before choosing this design.

`std::text` operates on bytes without locale or Unicode normalization.
`byte_len` includes embedded zero bytes. `line_count` counts each LF and a
nonempty final unterminated line. A lone CR is data. `ascii_word_count`
splits on space, tab, LF, vertical tab, form feed and CR. It does not
segment words in natural languages.
