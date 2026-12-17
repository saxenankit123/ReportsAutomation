from flask import Flask, jsonify, request, render_template, send_file
import pandas as pd
import pdfkit
import os
import zipfile
import datetime
import shutil
import threading
import time

app = Flask(__name__)
SUMMARY_FILE = "Summary.xlsx"
DOMAIN_GUIDANCE_FILE = "child_wellbeing_domain_guidance_english_hindi.xlsx"
UPLOAD_FOLDER = "uploads"
OUTPUT_FOLDER_BASE = "output"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

@app.route('/', methods=['GET', 'POST'])
def upload_file():
    if request.method == 'POST':
        file = request.files['file']
        language = request.form.get('language')
        isReport6th7th = request.form.get('is6th7th')
        if file:
            filepath = os.path.join(UPLOAD_FOLDER, file.filename)
            file.save(filepath)
            if isReport6th7th == "TRUE":
                output_folder = process_file_6th_7th(filepath,language)
            else:
                output_folder = process_file(filepath,language)
            zip_path = create_zip(output_folder)
            
            # Schedule cleanup after 5 seconds to ensure file transfer completes
            def delayed_cleanup():
                time.sleep(5)  # Wait for file transfer to finish
                cleanup(output_folder, zip_path, filepath)  # Delete all files

            threading.Thread(target=delayed_cleanup).start()  # Run cleanup in the background

            return send_file(zip_path, as_attachment=True)
    return render_template('upload.html')


@app.route('/report', methods=['GET'])
def generate_report():
    try:
        query_params = request.args.to_dict()  # Convert query params to dictionary

        if not query_params:
            return jsonify({"error": "Missing query parameters"}), 400
        output_folder = get_output_folder()
        pdf_path = generate_pdf(query_params,output_folder,"Hindi")

         # Schedule cleanup after 5 seconds to ensure file transfer completes
        def delayed_cleanup():
            time.sleep(5)  # Wait for file transfer to finish
            cleanup(output_folder, "", pdf_path)  # Delete all files

        threading.Thread(target=delayed_cleanup).start()  # Run cleanup in the background

        response = send_file(pdf_path, mimetype='application/pdf')
        response.headers["Content-Disposition"] = f'inline; filename="{os.path.basename(pdf_path)}"'        
        return response

    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/prescription', methods=['GET'])
def generate_prescription():
    try:
        query_params = request.args.to_dict()  # Convert query params to dictionary

        if not query_params:
            return jsonify({"error": "Missing query parameters"}), 400

        query_params.update(get_age_group_flags(query_params.get("age")))
        query_params["pregnant_woman"] = is_affirmative(query_params.get("pregnancy_status"))
        query_params["high_risk_patient"] = any(
            is_affirmative(query_params.get(field))
            for field in ("high_risk_patient", "referral_required", "referral")
        )

        if query_params.get("prescription_medicines"):
            medicine_list = query_params["prescription_medicines"].split("|", 1)

            medicines = [m.strip() for m in medicine_list[0].split(",") if m.strip()]

            quantities = (
                [q.strip() for q in medicine_list[1].split(",") if q.strip()]
                if len(medicine_list) > 1
                else []
            )

            query_params["prescription_medicines"] = "\n".join(
                f"{med} - {qty}"
                for med, qty in zip(medicines, quantities)
                if med and qty
            )
        output_folder = get_output_folder()
        pdf_path = generate_pdf_prescription(query_params, output_folder, "English")

         # Schedule cleanup after 5 seconds to ensure file transfer completes
        def delayed_cleanup():
            time.sleep(5)  # Wait for file transfer to finish
            cleanup(output_folder, "", pdf_path)  # Delete all files

        threading.Thread(target=delayed_cleanup).start()  # Run cleanup in the background

        response = send_file(pdf_path, mimetype='application/pdf')
        response.headers["Content-Disposition"] = f'inline; filename="{os.path.basename(pdf_path)}"'        
        return response

    except Exception as e:
        return jsonify({"error": str(e)}), 500


def get_age_group_flags(age):
    try:
        age = float(age)
    except (TypeError, ValueError):
        age = None

    return {
        "child_under_5": age is not None and 0 <= age <=5,
        "adolescent": age is not None and 10 <= age <= 19,
        "elderly": age is not None and age >= 60,
    }


def is_affirmative(value):
    return str(value).strip().lower() in {"yes", "true", "1", "pregnant"}


def load_summary():
    """Load the summary file and store responses in a dictionary."""
    df = pd.read_excel(SUMMARY_FILE)
    summary_dict = {}
    for _, row in df.iterrows():
        param = row['Parameter']
        if param not in summary_dict:
            summary_dict[param] = []
        summary_dict[param].append((row['Lower Score'], row['Higher Score'], row['Response'], row['Hindi Response']))
    return summary_dict

summary_data = load_summary()
domain_guidance_data = pd.read_excel(DOMAIN_GUIDANCE_FILE, sheet_name="Guidance")

def get_response(parameter, score,language):
    """Fetch response based on the score range for the given parameter."""
    score = int(score)
    if parameter in summary_data:
        for lower, upper, response, hindi_response in summary_data[parameter]:
            if lower <= score <= upper:
                if language == "Hindi":
                    return hindi_response
                else:
                    return response
    return "No response available."

def get_output_folder():
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    output_folder = f"{OUTPUT_FOLDER_BASE}_{timestamp}"
    os.makedirs(output_folder, exist_ok=True)
    return output_folder

def create_zip(output_folder):
    zip_filename = f"{output_folder}.zip"
    with zipfile.ZipFile(zip_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, _, files in os.walk(output_folder):
            for file in files:
                if file.endswith(".pdf") or file.endswith(".html"):
                    zipf.write(os.path.join(root, file), file)
    return zip_filename


def cleanup(folder_path, zip_path, uploaded_file):
    try:
        if os.path.exists(folder_path):
            shutil.rmtree(folder_path)  # Delete folder and all generated files
        if os.path.exists(zip_path):
            os.remove(zip_path)  # Delete the ZIP file
        if os.path.exists(uploaded_file):
            os.remove(uploaded_file)  # Delete the uploaded file
    except Exception as e:
        print(f"Error during cleanup: {e}")
    try:
        if os.path.exists(folder_path):
            shutil.rmtree(folder_path)  # Delete folder and all files inside it
        if os.path.exists(zip_path):
            os.remove(zip_path)  # Delete the zip file
    except Exception as e:
        print(f"Error during cleanup: {e}")


def process_file_6th_7th(filepath,language):
    df = pd.read_excel(filepath) if filepath.endswith('.xlsx') else pd.read_csv(filepath)
    df.rename(columns=lambda x: x.strip(), inplace=True)
    output_folder = get_output_folder()
    for index, row in df.iterrows():
        generate_pdf_6th_7th(row, output_folder,language)
    return output_folder

def process_file(filepath,language):
    df = pd.read_excel(filepath) if filepath.endswith('.xlsx') else pd.read_csv(filepath)
    df.rename(columns=lambda x: x.strip(), inplace=True)
    output_folder = get_output_folder()
    for index, row in df.iterrows():
        generate_pdf(row, output_folder,language)
    return output_folder

options = {
    "enable-local-file-access": "",
    "no-stop-slow-scripts": "",
    "disable-smart-shrinking": "",  # Prevents automatic image shrinking
    "dpi": "1000",  # Increase DPI for higher resolution
    "image-dpi": "1000",  # Ensures high-quality images
    "image-quality": "100",  # Sets highest quality for images
    "load-error-handling": "ignore",
    "print-media-type": "",
}

def generate_pdf_6th_7th(data,output_folder,language):
    data = clean_data(data)
    add_domain_guidance(data, language)
    rendered_html = create_html(data, language, "report_6th_7th")

    return create_pdf(data,rendered_html,output_folder,"report_6th_7th")


def add_domain_guidance(data, language):
    """Populate the five 6th/7th domain sections from their section scores."""
    domain_sections = [
        "Physical activities and health",
        "General Mood and Feeling",
        "Family and Free Time",
        "Friends",
        "School & Learning",
    ]

    for section_number, domain in enumerate(domain_sections, start=1):
        score_key = f"section_{section_number}_score"
        score = int(float(data[score_key]))
        lower_column = "Lower Bound"
        upper_column = "Upper Bound"
        domain_column = "Domain_Hindi" if language == "Hindi" else "Domain"
        status_column = "Status_Hindi" if domain_column == "Domain_Hindi" else "Status"
        summary_column = "Summary_Hindi" if domain_column == "Domain_Hindi" else "Summary"
        actions_column = "Actions_Hindi" if domain_column == "Domain_Hindi" else "Actions"
        domain_name = domain_guidance_data.loc[
            domain_guidance_data["Domain"] == domain, domain_column
        ].iloc[0]
        domain_rows = domain_guidance_data[domain_guidance_data["Domain"] == domain]
        lower_bounds = pd.to_numeric(domain_rows[lower_column], errors="coerce")
        upper_bounds = pd.to_numeric(domain_rows[upper_column], errors="coerce")
        lower_matches = lower_bounds.isna() | (lower_bounds <= score)
        upper_matches = upper_bounds.isna() | (score <= upper_bounds)
        match = domain_rows[lower_matches & upper_matches]
        if match.empty:
            raise ValueError(f"No guidance found for {domain} with score {score}")

        row = match.iloc[0]
        data[f"section_{section_number}_domain"] = domain_name
        data[f"section_{section_number}_status"] = row[status_column]
        data[f"section_{section_number}_summary"] = row[summary_column]
        data[f"section_{section_number}_actions"] = row[actions_column]


def generate_pdf(data,output_folder,language):
    data = clean_data(data)
    get_and_update_summary_for_scores(data,language)
    get_category(data,language)
    rendered_html = create_html(data,language,"report")

    return create_pdf(data,rendered_html,output_folder,"report")


def generate_pdf_prescription(data,output_folder,language):
    data = clean_data(data)
    rendered_html = create_html(data,language,"prescription")
    return create_pdf(data, rendered_html, output_folder, "prescription")

def clean_data(data):
    # Trim all string values in the dictionary
    data = {k: v.strip() if isinstance(v, str) else v for k, v in data.items()}
    
    date_string = str(data.get("Date", ""))
    date_part = date_string.split(" ")[0] if date_string else ""  # Take the first part

    data["Date"] = date_part

    return data

def get_and_update_summary_for_scores(data,language):
    data.update({
        param + "_summary": get_response(param, data.get(param, 0),language)
        for param in summary_data.keys()
    })

def create_html(data,language,type):
    data.update({'father_name':get_father_name(data)})

    if (type == "report"):
        if(language=="Hindi"):
            rendered_html = render_template("report_template_hindi.html", data=data)
        else:
            rendered_html = render_template("report_template_english.html", data=data)

    if (type == "report_6th_7th"):
        if language=="Hindi":
            rendered_html = render_template(
                "report_template_hindi_6th7th.html", data=data, language=language
            )
        else:
            rendered_html = render_template(
                "report_template_english_6th7th.html", data=data, language=language
            )

    if (type == "prescription"):
        rendered_html = render_template("prespcription_template_english.html", **data)

    # Convert static paths to absolute file paths
    static_folder = os.path.abspath("static")
    rendered_html = rendered_html.replace('/static/', f'file:///{static_folder}/')

    # Save HTML for debugging
    # html_path = os.path.join(output_folder, f"Report_{child_name}.html")
    # with open(html_path, "w", encoding="utf-8") as f:
    #    f.write(rendered_html)
    return rendered_html



def create_pdf(data,rendered_html,output_folder,type):


    if type == "report":
        pdf_path = get_unique_filename(data,output_folder)

    if type == "prescription":
        pdf_path = get_unique_filename_prescription(data,output_folder)

    if type == "report_6th_7th":
        pdf_path = get_unique_filename_report_6th_7th(data,output_folder)
    # Generate PDF
    pdfkit.from_string(rendered_html, pdf_path, options=options)
    return pdf_path

def get_unique_filename_report_6th_7th(data,output_folder):
    class_name = str(data.get('Class', 'Unknown')).replace(" ", "_")
    child_name = data.get('Name', 'Unknown')

    if pd.isna(child_name):
        child_name = "Unknown"
    else:
        child_name = str(child_name).replace(" ", "_")
    
    father_name = get_father_name(data)
    base_filename = f"{class_name}_{child_name}_{father_name}"
    extension = ".pdf"
    counter = 1

    # Construct initial file path
    pdf_path = os.path.join(output_folder, base_filename + extension)

    # Check if file exists, and if so, append a counter
    while os.path.exists(pdf_path):
        pdf_path = os.path.join(output_folder, f"{base_filename}_{counter}{extension}")
        counter += 1  # Increment counter if file exists

    return pdf_path
    
def get_unique_filename(data,output_folder):
    
    class_name = str(data.get('Class', 'Unknown')).replace(" ", "_")
    child_name = data.get('Name', 'Unknown')

    if pd.isna(child_name):
        child_name = "Unknown"
    else:
        child_name = str(child_name).replace(" ", "_")
    
    
    father_name = get_father_name(data)
    base_filename = f"{class_name}_{child_name}_{father_name}"
    extension = ".pdf"
    counter = 1

    # Construct initial file path
    pdf_path = os.path.join(output_folder, base_filename + extension)

    # Check if file exists, and if so, append a counter
    while os.path.exists(pdf_path):
        pdf_path = os.path.join(output_folder, f"{base_filename}_{counter}{extension}")
        counter += 1  # Increment counter if file exists

    return pdf_path


def get_unique_filename_prescription(data,output_folder):
    patient_id = str(data.get('patient_id') or "Unknown").replace(" ", "_")
    patient_name = str(data.get('patient_name') or "Unknown").replace(" ", "_")
    base_filename = f"{patient_id}_{patient_name}"
    extension = ".pdf"

    pdf_path = os.path.join(output_folder, base_filename + extension)
    counter = 1
    while os.path.exists(pdf_path):
        pdf_path = os.path.join(output_folder, f"{base_filename}_{counter}{extension}")
        counter += 1

    return pdf_path

def get_father_name(data):
    father_name = (
        data.get("Father's name") or  # Try straight apostrophe
        data.get("Father’s name") or  # Try curly apostrophe
        "Unknown"  # Default if both fail
    )
    if pd.notna(father_name):
        father_name = father_name.replace(" ", "_")
        return father_name
    else:
        return "Unknown"

def get_category(data,language):
    
    composite_score = int(data.get("composite_score"))
    
    match composite_score:
        case score if 0 <= score <= 42:
            if language == "Hindi":
                data["category"]="संतोषजनक"
            else:
                data["category"]="Insignificant Concern"
        case score if 43 <= score <= 84:
            if language == "Hindi":
                data["category"]="थोड़ी परेशानी"
            else:
                data["category"]="Mild Concern"
        case score if 85 <= score <= 126:
            if language == "Hindi":
                data["category"]="कम परेशानी"
            else:
                data["category"]="Moderate Concern"
        case score if 127 <= score < 168:
            if language == "Hindi":
                data["category"]="गंभीर परेशानी"
            else:
                data["category"]="Severe Concern"
        case _:
            if language == "Hindi":
                data["category"]="अमान्य स्कोर"
            else:
                data["category"]="Invalid score"

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)