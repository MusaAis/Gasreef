#!/usr/bin/env node
import fs from "node:fs";
import {main} from "../src/cli.js";

const output = text => process.stdout.write(text);
const error = text => process.stderr.write(text);
const code = await main(process.argv.slice(2), {
  out: output,
  err: error,
  env: process.env,
  readFile: path => fs.readFileSync(path, "utf8"),
  writeFile: (path, text) => fs.writeFileSync(path, text),
  now: () => new Date(),
});
process.exitCode = code;
