CREATE TABLE region (r_regionkey INT PRIMARY KEY, r_name VARCHAR(25));
CREATE TABLE nation (n_nationkey INT PRIMARY KEY, n_name VARCHAR(25), n_regionkey INT);
CREATE TABLE customer (c_custkey INT PRIMARY KEY, c_name VARCHAR(25), c_acctbal DECIMAL);
CREATE TABLE lineitem (l_orderkey INT, l_partkey INT, l_suppkey INT, l_linenumber INT, l_quantity DECIMAL, l_extendedprice DECIMAL, l_discount DECIMAL, l_tax DECIMAL);
