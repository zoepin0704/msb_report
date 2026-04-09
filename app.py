import io
import pandas as pd
from flask import Flask, request, send_file, render_template, jsonify

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024  # 100MB


def process_files(profile_file, account_file, transfer_file):
    # 1. 读取资料部分 — id + state
    df_profile = pd.read_excel(profile_file)[["id", "state"]]

    # 2. 读取账户部分 — cid + account_id + account_no
    df_account = pd.read_excel(account_file)[["cid", "account_id", "account_no"]]

    # 3. 读取 fiat transfer
    filename = transfer_file.filename if hasattr(transfer_file, "filename") else ""
    if filename.endswith(".csv"):
        df_transfer = pd.read_csv(transfer_file)
    else:
        df_transfer = pd.read_excel(transfer_file)

    # 4. 构建 account_no → state 映射
    mapping = df_account.merge(df_profile, left_on="cid", right_on="id", how="left")[
        ["account_no", "state"]
    ]

    # 5. transfer 关联 state（先删除已有的 state 列避免冲突）
    if "state" in df_transfer.columns:
        df_transfer = df_transfer.drop(columns=["state"])
    df_transfer = df_transfer.merge(
        mapping, left_on="Account No.", right_on="account_no", how="left"
    ).drop(columns=["account_no"])

    # 6. 按州统计 to / from crypto
    summary = (
        df_transfer.groupby(["state", "Description"])["Net Amt"]
        .agg(["sum", "count"])
        .reset_index()
    )
    summary.columns = ["state", "direction", "total_amount", "count"]

    pivot = summary.pivot(
        index="state", columns="direction", values=["total_amount", "count"]
    ).fillna(0)
    pivot.columns = [f"{col[1]}_{col[0]}" for col in pivot.columns]
    pivot = pivot.rename(
        columns={
            "transfer to crypto account_total_amount": "to_crypto_amount",
            "transfer from crypto account_total_amount": "from_crypto_amount",
            "transfer to crypto account_count": "to_crypto_count",
            "transfer from crypto account_count": "from_crypto_count",
        }
    )

    # 补全缺失列（以防某方向数据为空）
    for col in ["to_crypto_amount", "to_crypto_count", "from_crypto_amount", "from_crypto_count"]:
        if col not in pivot.columns:
            pivot[col] = 0

    pivot["to_crypto_count"] = pivot["to_crypto_count"].astype(int)
    pivot["from_crypto_count"] = pivot["from_crypto_count"].astype(int)
    pivot = pivot[
        ["to_crypto_amount", "to_crypto_count", "from_crypto_amount", "from_crypto_count"]
    ].reset_index()
    pivot = pivot.sort_values("to_crypto_amount", ascending=True)

    # 7. 加 Total 行
    total = pivot[["to_crypto_amount", "to_crypto_count", "from_crypto_amount", "from_crypto_count"]].sum()
    total_row = pd.DataFrame(
        [["Total", total["to_crypto_amount"], int(total["to_crypto_count"]),
          total["from_crypto_amount"], int(total["from_crypto_count"])]],
        columns=pivot.columns,
    )
    pivot = pd.concat([pivot, total_row], ignore_index=True)

    return df_transfer, pivot


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/process", methods=["POST"])
def process():
    try:
        profile_file = request.files["profile"]
        account_file = request.files["account"]
        transfer_file = request.files["transfer"]

        df_transfer, summary = process_files(profile_file, account_file, transfer_file)

        # 返回预览数据（summary表格）
        preview = summary.to_dict(orient="records")
        match_count = int(df_transfer["state"].notna().sum())
        total_rows = len(df_transfer)

        return jsonify({
            "success": True,
            "match_count": match_count,
            "total_rows": total_rows,
            "preview": preview,
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/download", methods=["POST"])
def download():
    try:
        profile_file = request.files["profile"]
        account_file = request.files["account"]
        transfer_file = request.files["transfer"]
        output_name = request.form.get("output_name", "fiat_transfer_summary").strip()
        if not output_name:
            output_name = "fiat_transfer_summary"

        _, summary = process_files(profile_file, account_file, transfer_file)

        buf = io.BytesIO()
        summary.to_csv(buf, index=False)
        buf.seek(0)

        return send_file(
            buf,
            mimetype="text/csv",
            as_attachment=True,
            download_name=f"{output_name}.csv",
        )
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


if __name__ == "__main__":
    print("启动服务：http://127.0.0.1:5001")
    app.run(debug=True, port=5001)
